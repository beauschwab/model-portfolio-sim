"""AFS fair-value change by rate scenario into AOCI and CET1 (`aoci-cet1-1`).

Rust owns the attribution, the phase-in arithmetic and the limit status. This module
only lines up the positions and the scenario prices the rate-shock run already
revalues at fixed base OAS on shared draws. The designation, tax rate, election,
schedule, CET1 and risk-weighted assets are supplied; none is inferred.
"""
import copy

import polars as pl

SCHEMA = 'aoci-cet1-1'
BOOKS = ('mbs', 'loans')

ROW_SCHEMA = dict(scenario=pl.String, step=pl.String, fraction=pl.Float64, afs_fair_value_change=pl.Float64,
                  deferred_tax_change=pl.Float64, aoci_change=pl.Float64, cet1_change=pl.Float64, cet1=pl.Float64,
                  cet1_ratio_pct=pl.Float64, ratio_change_bp=pl.Float64, applicability=pl.String,
                  min_cet1_ratio_pct=pl.Float64, headroom_pct=pl.Float64, status=pl.String,
                  unavailable_reason=pl.String)


def _controller(**request):
    from ..core.quant_native import enabled, term_call
    if enabled():
        return term_call('financial-controller-1', dict(op='aoci_cet1_report', **request))
    from . import aoci_cet1_reference as reference
    return reference.aoci_cet1_report(**request)


def _columns(book, frame):
    balance = next(name for name in ('balance', 'current_face', 'face') if name in frame.columns)
    return ('cusip' if book == 'mbs' else 'id'), balance


def books(policy):
    """Books the designation refers to, in report order."""
    named = {d['book'] for d in policy['designation']}
    return [book for book in BOOKS if book in named]


def positions(policy, valued):
    """Every position of the designated books with its base price; Rust applies the designation."""
    out = []
    for book in books(policy):
        frame = valued[book]
        ident, balance = _columns(book, frame)
        out += [dict(book=book, id=str(i), balance=float(b), base_price=float(p))
                for i, b, p in zip(frame[ident], frame[balance], frame['price'])]
    return out


def prices(policy, valued):
    return [float(p) for book in books(policy) for p in valued[book]['price']]


def report(policy, capital, base_valued, outcomes):
    """`outcomes` are (name, valued books or None, reason or None) for the instantaneous scenarios."""
    for book in books(policy):
        if base_valued.get(book) is None:
            raise ValueError(f'AFS designation refers to the {book} book, which this balance sheet does not hold')
    result = _controller(policy=copy.deepcopy(policy), capital=capital, positions=positions(policy, base_valued),
                         outcomes=[dict(name=name, prices=None if valued is None else prices(policy, valued),
                                        unavailable=reason) for name, valued, reason in outcomes])
    result['rows'] = pl.DataFrame(result['rows'], schema=ROW_SCHEMA)
    return result
