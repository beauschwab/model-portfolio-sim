"""Pydantic surface for the rates workbench API."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator, model_validator
from datetime import date

BookName = Literal["mbs", "loans", "debt", "deposits", "cds", "mm"]


class Market(BaseModel):
    """Par swap curve (10 pillars) + ATM vol surface rows [expiry, tenor, vol]."""
    swap_tenors: list[FiniteFloat] = [1, 2, 3, 4, 5, 7, 10, 15, 20, 30]
    swap_rates: list[FiniteFloat]
    vol_pts: list[list[FiniteFloat]] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def valid_market(self):
        if self.swap_tenors != [1, 2, 3, 4, 5, 7, 10, 15, 20, 30] or len(self.swap_rates) != 10:
            raise ValueError("expect the standard 10 curve pillars")
        if any(r <= -0.019 or r > 1 for r in self.swap_rates):
            raise ValueError("rates are outside the shifted model domain")
        if any(len(p) != 3 or min(p) <= 0 or p[0] + p[1] > 40 or p[2] > 5 for p in self.vol_pts):
            raise ValueError("vol rows require supported positive expiry, tenor and volatility")
        if len({(p[0], p[1]) for p in self.vol_pts}) != len(self.vol_pts):
            raise ValueError("duplicate volatility points")
        return self



class PythonBackendDeprecated(ValueError):
    """A historical/reference backend cannot execute through the application."""


class RiskSettings(BaseModel):
    # Accept historical snapshots for inspection; execution rejects Python below.
    compute_backend: Literal['python', 'rust'] = 'rust'
    n_paths: int = Field(128, ge=32, le=2048)
    n_paths_base: int = Field(512, ge=32, le=2048)
    n_threads: int = Field(0, ge=0, le=256)  # 0 = all available cores
    seed: int = Field(7, ge=0, le=2**32 - 203)
    horizon_months: int = Field(27, ge=3, le=120)
    shocks_bp: list[FiniteFloat] = Field(default=[-100, 100, 200, 300], min_length=1, max_length=16)

    def require_production_backend(self):
        if self.compute_backend != 'rust':
            raise PythonBackendDeprecated('PYTHON_BACKEND_DEPRECATED: select Rust in settings and rebuild libraries/sessions; Python is retained only as an independent engine test reference')

    @field_validator("n_threads")
    @classmethod
    def threads_available(cls, value):
        import numba
        if value > numba.config.NUMBA_NUM_THREADS:
            raise ValueError(f"at most {numba.config.NUMBA_NUM_THREADS} threads are available")
        return value

    @field_validator("shocks_bp")
    @classmethod
    def bounded_shocks(cls, value):
        if any(abs(v) > 2000 for v in value):
            raise ValueError("shocks must be within +/-2000 bp")
        return value



class AssumptionPatch(BaseModel):
    """Targeted model-assumption overrides (catalog at GET /assumptions)."""
    prepay: dict[str, FiniteFloat] | None = None
    deposit_segments: dict[str, dict[str, FiniteFloat]] | None = None
    cd_ew_params: list[FiniteFloat] | None = None


class MarketScenario(BaseModel):
    """Named 9Q market-path scenario in trader terms; each leg is a
    per-quarter list (<=9 values; last value extends to Q9)."""
    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    ust10y_bp: list[FiniteFloat] = Field(default_factory=list, max_length=9)
    twos_tens_bp: list[FiniteFloat] = Field(default_factory=list, max_length=9)
    spread_bp: list[FiniteFloat] = Field(default_factory=list, max_length=9)
    vol_bp: list[FiniteFloat] = Field(default_factory=list, max_length=9)

    @field_validator("ust10y_bp", "twos_tens_bp", "spread_bp", "vol_bp")
    @classmethod
    def bounded_legs(cls, values):
        if any(abs(v) > 2000 for v in values):
            raise ValueError("scenario legs must be within +/-2000 bp")
        return values


class RateShockLimit(BaseModel):
    """One board/ALCO limit. No entry for a metric and scenario is `unconfigured`, never a pass."""
    model_config = ConfigDict(extra="forbid")
    metric: Literal["eve", "nii_12m", "nii_24m"]
    scenario: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")
    applicability: Literal["internal_limit", "not_applicable"] = "internal_limit"
    max_decline_pct: FiniteFloat | None = Field(None, gt=0, le=100)

    @model_validator(mode="after")
    def limit_matches_applicability(self):
        if (self.applicability == "internal_limit") != (self.max_decline_pct is not None):
            raise ValueError("an internal limit requires max_decline_pct; not_applicable must omit it")
        return self


class RateShockPolicy(BaseModel):
    """`rate-shock-1` scenario conventions and limits; the engine validates the set as a whole."""
    model_config = ConfigDict(extra="forbid")
    schema_: Literal["rate-shock-1"] = Field("rate-shock-1", alias="schema")
    parallel_bp: list[FiniteFloat] = Field(default=[100, 200, 300, 400], max_length=8)
    ramp_bp: list[FiniteFloat] = Field(default=[200], max_length=8)
    ramp_months: int = Field(12, ge=1, le=120, strict=True)
    short_bp: FiniteFloat = Field(300, gt=0, le=2000)
    long_bp: FiniteFloat = Field(150, gt=0, le=2000)
    decay_years: FiniteFloat = Field(4, gt=0, le=100)
    steepener: tuple[FiniteFloat, FiniteFloat] = (-0.65, 0.9)
    flattener: tuple[FiniteFloat, FiniteFloat] = (0.8, -0.6)
    floor: FiniteFloat | None = Field(None, ge=-0.2, le=0.2)
    limits: list[RateShockLimit] = Field(default_factory=list, max_length=256)

    def engine(self) -> dict:
        return self.model_dump(by_alias=True, mode="json")


class RateShockPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: RateShockPolicy
    expected_revision: int = Field(ge=0)


class AfsDesignation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    book: Literal["mbs", "loans"]
    id_prefix: str = Field(min_length=1, max_length=64)


class PhaseInStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_ .-]+$")
    fraction: FiniteFloat = Field(ge=0, le=1)


class Cet1Limit(BaseModel):
    """Lowest permitted CET1 ratio. No limit is `unconfigured`, never a pass."""
    model_config = ConfigDict(extra="forbid")
    applicability: Literal["internal_limit", "not_applicable"] = "internal_limit"
    min_cet1_ratio_pct: FiniteFloat | None = Field(None, gt=0, le=100)

    @model_validator(mode="after")
    def limit_matches_applicability(self):
        if (self.applicability == "internal_limit") != (self.min_cet1_ratio_pct is not None):
            raise ValueError("an internal limit requires min_cet1_ratio_pct; not_applicable must omit it")
        return self


class AociCet1Policy(BaseModel):
    """`aoci-cet1-1` AFS designation and capital treatment; the engine validates it against the books."""
    model_config = ConfigDict(extra="forbid")
    schema_: Literal["aoci-cet1-1"] = Field("aoci-cet1-1", alias="schema")
    identity: str = Field(min_length=1, max_length=128, pattern=r"\S")
    designation: list[AfsDesignation] = Field(min_length=1, max_length=64)
    tax_rate: FiniteFloat = Field(ge=0, lt=1)
    opt_out_elected: bool
    phase_in: list[PhaseInStep] = Field(min_length=1, max_length=40)
    opening_excluded_aoci: FiniteFloat = 0.0
    limit: Cet1Limit | None = None

    def engine(self) -> dict:
        return self.model_dump(by_alias=True, mode="json")


class SuppliedCapital(BaseModel):
    """CET1 and risk-weighted assets from the bank's own capital report."""
    model_config = ConfigDict(extra="forbid")
    cet1: FiniteFloat
    rwa: FiniteFloat = Field(gt=0)


class AociCet1PolicyUpdate(BaseModel):
    """A null policy removes the capital section from the rate shock report."""
    model_config = ConfigDict(extra="forbid")
    policy: AociCet1Policy | None
    capital: SuppliedCapital | None = None
    expected_revision: int = Field(ge=0)


class RateShockRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    priority: Literal['interactive', 'background'] = 'interactive'


class ForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    scenario: Literal["baseline", "adverse", "median"]
    start_period: date
    horizon_months: int = Field(27, ge=3, le=120)
    alignment: Literal["relative_replay"] = "relative_replay"
    expected_revision: int = Field(ge=0)


class Program(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    product: str = "custom"
    side: Literal["asset", "liability"]
    rate_ref: Literal["short", "s2", "s5", "s10", "s30"]
    is_float: bool = False
    spread_bp: FiniteFloat = Field(ge=-2000, le=2000)
    term_m: int = Field(ge=1, le=360, strict=True)
    amort: Literal["bullet", "annuity", "cpr"] = "bullet"
    cpr_annual: FiniteFloat = Field(0.06, ge=0, lt=1)
    start_m: int = Field(ge=0, le=359, strict=True)
    end_m: int = Field(ge=0, le=359, strict=True)
    monthly_notional: FiniteFloat | None = Field(None, ge=0)
    reinvest_frac: FiniteFloat | None = Field(None, ge=0, le=1)
    reinvest_source: BookName | None = None

    @model_validator(mode="after")
    def valid_window_and_size(self):
        if self.end_m < self.start_m:
            raise ValueError("end_m must not precede start_m")
        if (self.monthly_notional is None) == (self.reinvest_frac is None):
            raise ValueError("provide monthly_notional or reinvest_frac, exclusively")
        if self.reinvest_frac is not None and self.reinvest_source is None:
            raise ValueError("reinvestment requires a source book")
        return self


class MarketProvenance(BaseModel):
    model_config = ConfigDict(extra='allow')
    curve: str | None = None
    volatility: str | None = None
    curve_as_of: str | None = None
    snapshot_id: str | None = None
    warnings: list[str] | None = None


class MarketView(Market):
    source: str
    revision: int
    provenance: MarketProvenance | None = None


class InputFingerprints(BaseModel):
    revision: int
    nodes: dict[str, str]


class StateStatus(BaseModel):
    revision: int
    library_ready: bool
    library_horizon: int | None
    worker_ready: bool | None = None
    library_schema: str | None = None
    library_templates: list[str] | None = None
    library_purchase_grid: list[int] | None = None
    library_reporting_ordinals: list[int] | None = None
    library_unit_grid: dict[str,list[int]] | None = None
    inputs: InputFingerprints | None = None


class StressCapabilities(BaseModel):
    durable: bool
    rust: bool
    large_book: bool
    scope_id: str | None


class RunRequest(BaseModel):
    kind: Literal["risk", "stress", "nii", "deposit_stress", "kpis", "strategy", "unitlib", "pricing", "whatif"]
    books: list[BookName] | None = None
    scenario: str | None = None
    spread_overrides_bp: dict[BookName, dict[str, FiniteFloat]] = Field(default_factory=dict)
    assumption_overrides: dict[BookName, dict[str, dict[str, FiniteFloat]]] = Field(default_factory=dict)
    calibration_mode: Literal['hold', 'recalibrate'] = 'hold'
    include_analytics: bool = False
    backend: Literal['rust'] = 'rust'
    expected_revision: int | None = Field(None, ge=0)
    # "background" marks an automatic downstream refresh; it waits behind
    # every queued request a person is waiting on.
    priority: Literal['interactive', 'background'] = 'interactive'

    @model_validator(mode="after")
    def pricing_overrides(self):
        if self.spread_overrides_bp and self.kind not in ("pricing", "whatif"):
            raise ValueError("spread_overrides_bp is supported only for pricing/whatif runs")
        if (self.assumption_overrides or self.calibration_mode != 'hold') and self.kind != 'whatif':
            raise ValueError('temporary assumptions and recalibration require a whatif run')
        if self.include_analytics and self.kind not in ('pricing', 'whatif'):
            raise ValueError('pricing analytics/backend options require pricing or whatif')
        if any(abs(v) > 2000 for rows in self.spread_overrides_bp.values() for v in rows.values()):
            raise ValueError("instrument spread shifts must be within +/-2000 bp")
        if self.books is not None and len(set(self.books)) != len(self.books):
            raise ValueError("books must not contain duplicates")
        return self


class JobStatus(BaseModel):
    """Status/progress only -- the computed result is fetched separately as an
    Arrow envelope from GET /jobs/{id}/result. Extra keys in the JOBS dict
    (notably the raw `result`) are ignored by pydantic, so JobStatus(**job)
    never tries to JSON-encode the held DataFrames."""
    id: str
    kind: str
    status: Literal["queued", "running", "done", "error"]
    detail: str | None = None
    progress: dict[str, Any] | None = None
    revision: int = 0
    market_provenance: dict[str, Any] | None = None


class Allocation(BaseModel):
    template: str = Field(min_length=1,max_length=200)
    purchase_m: int = Field(ge=0, le=359, strict=True)
    notional: FiniteFloat = Field(ge=0)

class CommercialConstraint(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    template: str
    sense: Literal[">=", "<="]
    rhs: FiniteFloat = Field(ge=0)

    @field_validator("template")
    @classmethod
    def known_template(cls, value):
        if value in ("ALL_ASSET", "ALL_LIAB"):
            return value
        from portfolio_risk.strategy.unitlib import TEMPLATES
        if value not in TEMPLATES:raise ValueError('unknown template')
        return value


class OptimizeRequest(BaseModel):
    lcr_min: FiniteFloat = Field(1.10, gt=0, le=10)
    nsfr_min: FiniteFloat = Field(1.05, gt=0, le=10)
    cet1_min: FiniteFloat = Field(0.10, gt=0, lt=1)
    eve_limit: FiniteFloat = Field(0.15, gt=0, le=1)
    max_total_assets: FiniteFloat = Field(3e10, gt=0)
    cash_budget: FiniteFloat = Field(0, ge=0)
    commercial: list[CommercialConstraint] = Field(default_factory=list, max_length=100)
    capital_limits: list[dict] = Field(default_factory=list, max_length=2048)
    scenarios: list[str] = Field(default_factory=list, max_length=12)


class DecisionBuildRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    options: OptimizeRequest = Field(default_factory=OptimizeRequest)


class DecisionUpdateRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    version: int = Field(ge=0)
    edits: dict[str, dict[str, FiniteFloat | None]] = Field(default_factory=dict, max_length=10000)
    templates: dict[str, dict[str, FiniteFloat | None]] = Field(default_factory=dict, max_length=7)
    constraints: OptimizeRequest | None = None


class DecisionEvalRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    version: int = Field(ge=0)
    allocation: list[Allocation] = Field(max_length=4096)


class BalanceStressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    specification: dict[str, Any]

    @field_validator("specification")
    @classmethod
    def valid_stress_specification(cls, value):
        from portfolio_risk.analytics.balance_stress import validate
        validate(value)
        return value


class SavedBalanceStressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    specification: dict[str, Any]
    position_mapping: dict[str, dict[str, Any]] = Field(max_length=2000)
    amount_scale: FiniteFloat = Field(gt=0, le=1e9)
    allocation: list[Allocation] = Field(default_factory=list, max_length=2000)
    template_mapping: dict[str, dict[str, Any]] = Field(default_factory=dict, max_length=100)
    observations: list[dict[str, Any]] = Field(default_factory=list, max_length=10000)
    calibration: dict[str, Any] | None = None


class StreamedBalanceStressRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)
    specification: dict[str, Any]
    backend: Literal['rust'] = 'rust'
    large_book: bool = False

    @model_validator(mode='after')
    def valid_specification(self):
        from portfolio_risk.analytics.balance_stress import validate
        validate(self.specification, max_positions=60000 if self.large_book else 2000,
                 max_work=90_000_000 if self.large_book else 3_000_000)
        return self


class DatedBalanceStressRequest(BaseModel):
    """Explicit source-owned scheduled recognition; quant admission stays native."""
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)
    specification: dict[str, Any]
    large_book: bool = False

    @model_validator(mode='after')
    def valid_specification(self):
        from portfolio_risk.analytics.ledger_native import validate_spec
        if self.specification.get('schema') != 'dated-ledger-1':
            raise ValueError('Select the dated-ledger-1 contract explicitly')
        validate_spec(self.specification, max_positions=60000 if self.large_book else 2000,
                      max_work=90_000_000 if self.large_book else 3_000_000)
        return self


class CreditBalanceStressRequest(BaseModel):
    """Explicit source-owned joint credit; native admission includes work bounds."""
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)
    specification: dict[str, Any]
    large_book: bool = False

    @model_validator(mode='after')
    def valid_specification(self):
        from portfolio_risk.analytics.ledger_native import validate_spec
        if self.specification.get('schema') != 'credit-ledger-1':
            raise ValueError('Select the credit-ledger-1 contract explicitly')
        validate_spec(self.specification, max_positions=60000 if self.large_book else 2000,
                      max_work=90_000_000 if self.large_book else 3_000_000)
        return self


class CreditPathBalanceStressRequest(BaseModel):
    """Explicit realized credit path ownership with native structural admission."""
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)
    specification: dict[str, Any]
    large_book: bool = False

    @model_validator(mode='after')
    def valid_specification(self):
        from portfolio_risk.analytics.ledger_native import validate_spec
        if self.specification.get('schema') != 'credit-path-ledger-1':
            raise ValueError('Select the credit-path-ledger-1 contract explicitly')
        validate_spec(self.specification,max_positions=60000 if self.large_book else 2000,
            max_work=90_000_000 if self.large_book else 3_000_000)
        return self


class ModeledBalanceStressRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision:int=Field(ge=0)
    specification:dict
    large_book:bool=False

    @field_validator('specification')
    @classmethod
    def finite_source(cls,value):
        import json
        if value.get('schema') not in {'graph-dated-ledger-1','driven-credit-ledger-1','deposit-graph-dated-ledger-1','deposit-graph-income-ledger-1','deposit-revised-income-ledger-1','deposit-performing-income-ledger-1','deposit-performing-portfolio-ledger-2','mortgage-mixed-accounting-1','commercial-credit-ledger-1','commercial-generated-candidate-journal-1','commercial-generated-candidate-fee-journal-1'}:raise ValueError('unsupported modeled source ledger schema')
        bound=1024*1024 if value.get('schema') in {'deposit-revised-income-ledger-1','deposit-performing-income-ledger-1','deposit-performing-portfolio-ledger-2','commercial-credit-ledger-1','commercial-generated-candidate-journal-1','commercial-generated-candidate-fee-journal-1'} else 32*1024*1024
        if len(json.dumps(value,allow_nan=False,separators=(',',':')).encode())>bound-1024:raise ValueError('modeled ledger input exceeds declared byte bound')
        return value
