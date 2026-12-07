"""Repository-shaped state facade and engine adapters.

Module dictionaries are a worker-local materialization of durable revisions.
The explicit memory execution mode is retained for isolated engine tests.
"""
from __future__ import annotations

import copy
import sys
from contextvars import ContextVar
import hashlib
import heapq
import itertools
import io
import json
import struct
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import polars as pl

from .schemas import MarketScenario, RiskSettings
from .contracts import WorkspaceSnapshot, PreparedLibraryBundle, QueueFull
from . import state_views
from . import telemetry, job_queue, pricing_jobs, income_jobs, strategy_jobs, ledger_jobs, demo_inputs

_owner = sys.modules[__name__]

_LOCK = threading.RLock()
_POOL = ThreadPoolExecutor(max_workers=1)   # numba kernels saturate cores
# Queued jobs waiting for the single worker, as a heap of (rank, sequence, id, run).
# Background refreshes rank behind requests a person is waiting on.
_PENDING: list = []
_SEQ = itertools.count()
PRIORITIES = ("interactive", "background")
_CUR_JID: str | None = None                 # job on the single worker thread
KRD_PILLARS = 10                             # curve pillars bumped for key-rate durations

BOOKS: dict[str, pl.DataFrame] = {}
TAPES: dict[str, dict] = {}
COHORT_PUBLICATIONS: dict[str, dict] = {}
MARKET: dict[str, Any] = {}
SCENARIOS: dict[str, MarketScenario] = {}
SETTINGS = RiskSettings()
JOBS: dict[str, dict] = {}
DEP_HIST: pl.DataFrame | None = None
MBS_HISTS = None
ASOF = None
EQUITY = 0.0
HEDGES = None
PROGRAMS: dict[str, dict] = {}
UNITLIB = None
BASE_KPIS = None  # legacy names retained for callers; evaluations use CACHE atomically
CACHE: PreparedLibraryBundle = {}
PRICING: dict = {}  # bounded content-keyed engine cache, independent of library publication
DECISIONS: dict = {}  # opaque session id -> engine session and input revision
STATE_META = {"revision": 0}
ASSUMPTIONS: dict = {}
_RUN_STATE = ContextVar("application_run_state", default=None)
MAX_JOBS = 50
MAX_QUEUE = 32
MAX_RESULT_BYTES = 256 * 1024 * 1024
JOB_TTL_SECONDS = 3600


def snapshot_local() -> WorkspaceSnapshot:
    with _LOCK:
        return {"books": {k: v.clone() for k, v in BOOKS.items()},
                "tapes": copy.deepcopy(TAPES), "cohort_publications": copy.deepcopy(COHORT_PUBLICATIONS),
                "market": copy.deepcopy(MARKET), "scenarios": copy.deepcopy(SCENARIOS),
                "settings": SETTINGS.model_copy(deep=True), "dep_hist": DEP_HIST,
                "mbs_hists": MBS_HISTS, "asof": ASOF, "equity": EQUITY,
                "hedges": HEDGES, "programs": copy.deepcopy(PROGRAMS),
                "assumptions": copy.deepcopy(ASSUMPTIONS), "revision": STATE_META["revision"]}


def snapshot() -> WorkspaceSnapshot:
    from . import persistence
    with _LOCK:
        persistence.refresh()
        return snapshot_local()


def current_state() -> WorkspaceSnapshot:
    return _RUN_STATE.get() or snapshot()


def restore_snapshot(state: WorkspaceSnapshot) -> None:
    state_views.restore(_owner, state)

# ---- input fingerprints: the leaves of the client's recalculation graph ----------
# Each node is a content hash of one slice of the committed snapshot, so every API
# replica and the worker agree on what changed between two revisions without any
# extra bookkeeping. A result depends on a set of nodes; when none of them changed,
# the result is still current even though the revision moved.
_FINGERPRINTS: dict = {"revision": None, "inputs": {}}
# snapshot keys that only the cohort workflow reads; no base result depends on them
_COHORT_KEYS = ("tapes", "cohort_publications")
_NODE_KEYS = ("books", "market", "settings", "assumptions", "scenarios", "revision") + _COHORT_KEYS


def _digest(value, h) -> None:
    """Feed a canonical encoding of a snapshot value into hash ``h``."""
    if isinstance(value, pl.DataFrame):
        h.update(b"F" + repr(value.schema).encode())
        plain = [c for c, t in value.schema.items() if t != pl.Object]
        if plain:
            buf = io.BytesIO()
            value.select(plain).rechunk().write_ipc(buf, compression="uncompressed")
            h.update(hashlib.sha256(buf.getvalue()).digest())
        for c in (c for c, t in value.schema.items() if t == pl.Object):
            h.update(c.encode())
            for item in value[c].to_list():
                _digest(item, h)
    elif isinstance(value, np.ndarray):
        h.update(b"A" + str(value.dtype).encode() + str(value.shape).encode() + np.ascontiguousarray(value).tobytes())
    elif isinstance(value, dict):
        h.update(b"D")
        for k in sorted(value, key=repr):
            h.update(repr(k).encode())
            _digest(value[k], h)
    elif isinstance(value, (list, tuple)):
        h.update(b"L%d" % len(value))
        for item in value:
            _digest(item, h)
    elif hasattr(value, "model_dump"):
        _digest(value.model_dump(), h)
    else:
        h.update(repr(value).encode())
    h.update(b";")


def _fingerprint(value) -> str:
    h = hashlib.sha256()
    _digest(value, h)
    return h.hexdigest()[:16]


def input_fingerprints(state=None) -> dict:
    """``{"revision": r, "nodes": {...}}``: a content hash per input node of the
    snapshot at revision ``r``, memoised by revision. The revision travels with the
    hashes so a caller never files them under a revision they were not computed at.

    Nodes: ``books:<name>``, ``market``, ``settings``, ``assumptions:deposits``,
    ``assumptions:cds``, ``assumptions:other``, ``rate_shock_policy``, ``scenarios``, ``cohorts`` and
    ``context`` (every other snapshot key, so an input added later is covered)."""
    state = state or snapshot()
    with _LOCK:
        if _FINGERPRINTS["revision"] == state["revision"]:
            return {"revision": state["revision"], "nodes": dict(_FINGERPRINTS["inputs"])}
    assumptions = state["assumptions"]
    nodes = {f"books:{name}": _fingerprint(frame) for name, frame in state["books"].items()}
    nodes["market"] = _fingerprint(state["market"])
    nodes["settings"] = _fingerprint(state["settings"])
    nodes["assumptions:deposits"] = _fingerprint(assumptions.get("deposit_segments"))
    nodes["assumptions:cds"] = _fingerprint(assumptions.get("cd_ew_params"))
    nodes["assumptions:other"] = _fingerprint({k: v for k, v in assumptions.items()
                                              if k not in ("deposit_segments", "cd_ew_params", "rate_shock_policy",
                                                           "aoci_cet1_policy")})
    # Limits, shock conventions and the capital treatment feed only the rate shock report, never a base result.
    # Without a capital policy the node keeps the hash it had before that policy existed.
    capital = assumptions.get("aoci_cet1_policy")
    shock = assumptions.get("rate_shock_policy")
    nodes["rate_shock_policy"] = _fingerprint(shock if capital is None else [shock, capital])
    nodes["scenarios"] = _fingerprint(state["scenarios"])
    nodes["cohorts"] = _fingerprint({k: state.get(k) for k in _COHORT_KEYS})
    nodes["context"] = _fingerprint({k: v for k, v in state.items() if k not in _NODE_KEYS and not k.startswith("_")})
    with _LOCK:
        _FINGERPRINTS.update(revision=state["revision"], inputs=nodes)
    return {"revision": state["revision"], "nodes": dict(nodes)}


def state_summary() -> dict:
    """`/state` body: the revision, its input fingerprints and the library flags,
    all from one snapshot, so the revision and the fingerprints always match."""
    state = snapshot()
    inputs = input_fingerprints(state)
    with _LOCK:
        current = STATE_META["revision"] == state["revision"]
        library = CACHE.get("library", {}) if current else {}
        return {"revision": state["revision"], "inputs": inputs,
                "library_ready": bool(CACHE) and current, "library_horizon": library.get("horizon"),
                **library_metadata(library)}


def changed():
    """Caller holds the repository lock; invalidate the published cache bundle."""
    global UNITLIB, BASE_KPIS
    from . import persistence
    persistence.changed()
    STATE_META["revision"] += 1
    CACHE.clear()
    UNITLIB = BASE_KPIS = None


def replace_book(name, rows):
    from .books import normalize_book
    with _LOCK:
        frame = normalize_book(name, rows, BOOKS[name], ASOF)
        BOOKS[name] = frame
        COHORT_PUBLICATIONS.pop(name, None)
        changed()
    return len(frame)


def market_view():
    with _LOCK:
        return {"swap_tenors": [1, 2, 3, 4, 5, 7, 10, 15, 20, 30],
                "swap_rates": MARKET["swap_rates"].tolist(), "vol_pts": MARKET["vol_pts"].tolist(),
                "source": MARKET.get("source", ""), "revision": STATE_META["revision"],
                "provenance": copy.deepcopy(MARKET.get("provenance", {}))}


def replace_market(m):
    with _LOCK:
        MARKET.update(swap_rates=np.array(m.swap_rates), vol_pts=np.array(m.vol_pts),
                      source="Manually supplied research market", provenance={
                          "curve": "assumed", "volatility": "assumed",
                          "warnings": ["Manually supplied inputs; source snapshot association cleared."]})
        changed()


def fetch_research_data(req):
    from .market_data import fetch_snapshot, summary
    report("Downloading research data", 0.1)
    result = fetch_snapshot(req)
    report("Research snapshot saved", 1.0)
    return summary(result)


def apply_research_curve(sid, expected_revision):
    from .market_data import DataError, get_snapshot
    from .schemas import Market
    snap = get_snapshot(sid)
    curve = snap.get("curve")
    if snap["dataset"] != "eris_sofr" or not curve:
        raise DataError("only an Eris discount-curve snapshot can replace the active curve")
    with _LOCK:
        if STATE_META["revision"] != expected_revision:
            raise RuntimeError("inputs changed while reviewing this snapshot; reload before applying")
        checked = Market(swap_rates=curve["swap_rates"], vol_pts=MARKET["vol_pts"].tolist())
        prior_vol = MARKET.get("provenance", {}).get("volatility", "assumed")
        warnings = list(snap["warnings"])
        warnings.append(f"Book valuation date remains {ASOF}; market date is {curve['as_of']}. This is a research repricing of the existing book, not an aged portfolio.")
        MARKET.update(swap_rates=np.array(checked.swap_rates), source=f"Eris SOFR {curve['as_of']} Â· derived research curve",
                      provenance={"snapshot_id": sid, "curve": "derived", "curve_as_of": curve["as_of"],
                                  "volatility": prior_vol, "warnings": warnings,
                                  "projection": copy.deepcopy(curve)})
        changed()
        return market_view()


def prune_jobs():
    return job_queue.prune_jobs(_owner)


def job_status(jid):
    from . import persistence
    if persistence.REPO is not None:
        return persistence.job_status(jid)
    with _LOCK:
        prune_jobs()
        j = JOBS[jid]
        return copy.deepcopy({k: v for k, v in j.items() if k != "result"})


def job_result(jid):
    from . import persistence
    if persistence.REPO is not None:
        return persistence.job_result(jid)
    with _LOCK:
        prune_jobs()
        j = JOBS[jid]
        if j["status"] != "done":
            raise RuntimeError(f"job {j['status']}")
        return j["result"]


def balance_sheet(state):
    return income_jobs.balance_sheet(_owner, state)


def base_calibration(state):
    return income_jobs.base_calibration(_owner, state)



def seed_demo():
    return demo_inputs.seed_demo(_owner)


def apply_scenario(sc: MarketScenario, quarter: int, state=None) -> tuple[np.ndarray, np.ndarray, float]:
    return pricing_jobs.apply_scenario(_owner, sc, quarter, state)


from .result_transport import (ARROW_ENVELOPE_MIME, _arrow_safe, _frames_to_arrow,
                               _pack_envelope, to_arrow_envelope)


def report(stage: str | None=None, pct: float | None=None, log: str | None=None, **inc: float) -> None:
    return telemetry.report(_owner, stage, pct, log, **inc)


def node(nid: str, *, parent: str | None=None, label: str | None=None, kind: str | None=None, status: str | None=None, detail: str | None=None, **stat: float) -> None:
    return telemetry.node(_owner, nid, parent=parent, label=label, kind=kind, status=status, detail=detail, **stat)


def compute_run_plan(kind: str, books: list[str], state=None) -> dict:
    return telemetry.compute_run_plan(_owner, kind, books, state)


def submit(kind: str, fn, *args, plan: dict | None=None, state=None, priority="interactive") -> str:
    return job_queue.submit(_owner, kind, fn, *args, plan=plan, state=state, priority=priority)


def _run_next() -> None:
    """One pool task per queued job; each runs the best job waiting at that moment."""
    with _LOCK:
        if not _PENDING:
            return
        run = heapq.heappop(_PENDING)[-1]
    run()


def cancel_job(jid: str) -> bool:
    """Cancel a queued in-memory job. A running kernel is not interruptible; its
    result is discarded instead, so a cancelled job never reports done."""
    with _LOCK:
        job = JOBS.get(jid)
        if job is None:
            raise KeyError(jid)
        if job["status"] not in ("queued", "running"):
            return False
        job["status"], job["detail"], job["finished_at"] = "error", "cancelled", time.time()
        job["_cancelled"] = True
        return True


# ---- engine adapters (each returns JSON-able frames) -------------------------

def pricing_scope(state, books, overrides):
    return pricing_jobs.pricing_scope(_owner, state, books, overrides)


def run_pricing(books, sr, vp, spread_shift=0.0, overrides=None, options=None):
    return pricing_jobs.run_pricing(_owner, books, sr, vp, spread_shift, overrides, options)


def run_risk_all(books: list[str], sr, vp, spread_shift: float=0.0, scenario=False):
    return pricing_jobs.run_risk_all(_owner, books, sr, vp, spread_shift, scenario)


def run_stress_all(books, sr, vp, scenario=False, spread_shift=0.0):
    return pricing_jobs.run_stress_all(_owner, books, sr, vp, scenario, spread_shift)


def run_nii(sr, vp, *, node_parent: str | None=None, node_prefix: str='nii'):
    return income_jobs.run_nii(_owner, sr, vp, node_parent=node_parent, node_prefix=node_prefix)


def run_kpis_scenario(sr, vp, scenario=False, spread_shift=0.0):
    return income_jobs.run_kpis_scenario(_owner, sr, vp, scenario, spread_shift)


def run_kpis(sr, vp, oas_by_book=None):
    return income_jobs.run_kpis(_owner, sr, vp, oas_by_book)


def build_unitlib_job(sr, vp):
    return strategy_jobs.build_unitlib_job(_owner, sr, vp)


def eval_strategy_sync(allocations: list[dict]):
    return strategy_jobs.eval_strategy_sync(_owner, allocations)


def run_strategy_job(sr, vp):
    return strategy_jobs.run_strategy_job(_owner, sr, vp)


def run_optimize_job(sr, vp, opt: dict):
    return strategy_jobs.run_optimize_job(_owner, sr, vp, opt)


def rate_shock_policy(state=None):
    return income_jobs.rate_shock_policy(_owner, state or snapshot())


def check_capital_policy(saved, state):
    return income_jobs.check_capital_policy(_owner, saved, state)


def run_rate_shocks():
    return income_jobs.run_rate_shocks(_owner)


def run_scenario_grid(sc: MarketScenario):
    return income_jobs.run_scenario_grid(_owner, sc)


def prepare_forecast(req):
    return income_jobs.prepare_forecast(_owner, req)


def run_forecast(plan, provenance):
    return income_jobs.run_forecast(_owner, plan, provenance)


def run_balance_stress(specification):
    return ledger_jobs.run_balance_stress(_owner, specification)


def run_treasury(specification):
    return ledger_jobs.run_treasury(_owner, specification)


def run_saved_balance_stress(request):
    return ledger_jobs.run_saved_balance_stress(_owner, request)


def run_streamed_balance_stress(request):
    return ledger_jobs.run_streamed_balance_stress(_owner, request)


def run_dated_balance_stress(request):
    return ledger_jobs.run_dated_balance_stress(_owner, request)


def run_credit_balance_stress(request):
    return ledger_jobs.run_credit_balance_stress(_owner, request)


def run_credit_path_balance_stress(request):
    return ledger_jobs.run_credit_path_balance_stress(_owner,request)


def run_model_analysis(request):
    return ledger_jobs.run_model_analysis(_owner, request)


def build_aged_unitlib_job(request):
    return ledger_jobs.build_aged_unitlib(_owner,request)


def library_metadata(library=None):
    library=CACHE.get('library',{}) if library is None else library
    return dict(library_schema=library.get('preparation_schema'),
        library_templates=list(library.get('templates',{})),
        library_purchase_grid=library.get('grid_m'),
        library_reporting_ordinals=library.get('reporting_ordinals'),
        library_unit_grid={name:sorted({u['h'] for u in library.get('units',[]) if u['template']==name})
                           for name in library.get('templates',{})})


# Storage sees an explicit state port, never imports concrete feature handlers.
from . import persistence
persistence.bind_workspace(_owner)


def run_modeled_balance_stress(request):
    return ledger_jobs.run_modeled_balance_stress(_owner,request)
