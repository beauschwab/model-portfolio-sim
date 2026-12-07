"""AFS fair-value change by rate scenario into AOCI and CET1 (`aoci-cet1-1`).

Gates: native attribution, phase-in and limit status against the independent
reference and hand values; rejection of unsupported or unmatched inputs; the
integrated rate-shock report against the Python reference engine and against
AFS marks recomputed from the revalued positions; and that the production path
calls no Python financial stage and leaves the EVE/NII report unchanged.
"""
import math
from dataclasses import replace

import polars as pl
import pytest

from portfolio_risk import demo
from portfolio_risk.analytics import aoci_cet1, aoci_cet1_reference, calibration, rate_shocks, rate_shocks_reference
from portfolio_risk.core.native import library_path
from portfolio_risk.core.runtime import RunConfig, run_context

pytestmark = pytest.mark.skipif(not library_path().is_file(), reason='build native products')
CONFIG = RunConfig(7, 9, 12, compute_backend='python')
RUST = replace(CONFIG, compute_backend='rust')
FIELDS = ('fraction', 'afs_fair_value_change', 'deferred_tax_change', 'aoci_change', 'cet1_change', 'cet1',
          'cet1_ratio_pct', 'ratio_change_bp', 'min_cet1_ratio_pct', 'headroom_pct')


def forbidden(*args, **kwargs):
    raise AssertionError('Python financial stage called')


def policy(**changes):
    return dict(schema='aoci-cet1-1', identity='alco-2026-q4', designation=[dict(book='mbs', id_prefix='AFS')],
                tax_rate=0.25, opt_out_elected=False,
                phase_in=[dict(label='year_1', fraction=0.2), dict(label='year_3', fraction=0.6),
                          dict(label='full', fraction=1.0)],
                opening_excluded_aoci=-40.,
                limit=dict(applicability='internal_limit', min_cet1_ratio_pct=9.0)) | changes


POSITIONS = [dict(book='mbs', id='AFS1', balance=1000., base_price=100.), dict(book='mbs', id='HTM1', balance=5000., base_price=90.),
             dict(book='mbs', id='AFS2', balance=2000., base_price=95.), dict(book='loans', id='AFS9', balance=700., base_price=100.)]
CAPITAL = dict(cet1=1000., rwa=10000., source='supplied')
OUTCOMES = [dict(name='up', prices=[90., 50., 90., 10.], unavailable=None),
            dict(name='down', prices=[104., 99., 97.5, 150.], unavailable=None),
            dict(name='far', prices=None, unavailable='the model could not value this scenario')]


def call(p, capital=CAPITAL, positions=POSITIONS, outcomes=OUTCOMES):
    with run_context(RUST):
        return aoci_cet1._controller(policy=p, capital=capital, positions=positions, outcomes=outcomes)


@pytest.mark.parametrize('changes', [dict(), dict(opt_out_elected=True), dict(limit=None), dict(tax_rate=0.),
                                     dict(limit=dict(applicability='not_applicable', min_cet1_ratio_pct=None)),
                                     dict(designation=[dict(book='mbs', id_prefix='AFS'), dict(book='loans', id_prefix='AFS9')])])
def test_report_matches_the_independent_reference(changes):
    p = policy(**changes)
    expected = aoci_cet1_reference.aoci_cet1_report(p, CAPITAL, POSITIONS, OUTCOMES)
    actual = call(p)
    assert (actual['status'], actual['counts'], actual['identity']) == (expected['status'], expected['counts'], 'alco-2026-q4')
    assert len(actual['rows']) == len(expected['rows']) == 12
    for a, e in zip(actual['rows'], expected['rows']):
        assert [a[k] for k in ('scenario', 'step', 'status', 'applicability', 'unavailable_reason')] == [
            e[k] for k in ('scenario', 'step', 'status', 'applicability', 'unavailable_reason')]
        for key in FIELDS:
            assert a[key] == pytest.approx(e[key], rel=1e-13, abs=1e-10) if e[key] is not None else a[key] is None, key
    for key in ('positions', 'balance', 'fair_value'):
        assert actual['afs'][key] == pytest.approx(expected['afs'][key], rel=1e-14)
    assert actual['capital'] == pytest.approx(expected['capital'])
    assert set(actual['conventions']) >= {'designation', 'fair_value', 'tax', 'cet1', 'phase_in', 'not_modelled', 'limits'}


def test_hand_values_through_tax_and_phase_in():
    out = call(policy())
    rows = {(r['scenario'], r['step']): r for r in out['rows']}
    # AFS1 loses 10 points on 1,000 and AFS2 5 points on 2,000: -200 before tax. HTM and the loan are ignored.
    up = rows['up', 'full']
    assert (up['afs_fair_value_change'], up['deferred_tax_change'], up['aoci_change']) == (-200., 50., -150.)
    assert up['cet1_change'] == -190. and up['cet1'] == 810.               # opening -40 plus -150, fully recognised
    assert up['cet1_ratio_pct'] == pytest.approx(8.1) and up['ratio_change_bp'] == pytest.approx(-190.)
    assert up['status'] == 'breach' and up['headroom_pct'] == pytest.approx(-0.9)
    assert rows['up', 'year_1']['cet1_change'] == pytest.approx(-38.) and rows['up', 'year_1']['status'] == 'within_limit'
    assert rows['up', 'year_3']['cet1_change'] == pytest.approx(-114.)
    assert rows['down', 'full']['afs_fair_value_change'] == pytest.approx(90.)   # +4 x 1,000 and +2.5 x 2,000
    assert rows['down', 'full']['cet1_change'] == pytest.approx(27.5)
    assert rows['base', 'full']['cet1_change'] == -40. and rows['base', 'full']['afs_fair_value_change'] == 0.
    assert rows['far', 'full']['cet1'] is None and rows['far', 'full']['status'] == 'unavailable'
    assert out['afs'] == dict(positions=2, balance=3000., fair_value=2900.)
    assert out['status'] == 'breach'
    opted = {(r['scenario'], r['step']): r for r in call(policy(opt_out_elected=True))['rows']}
    assert opted['up', 'full']['aoci_change'] == -150. and opted['up', 'full']['cet1_change'] == 0.
    assert all(r['status'] == 'unconfigured' for r in call(policy(limit=None))['rows'])     # no limit is never a pass


@pytest.mark.parametrize('changes', [
    dict(schema='aoci-cet1-2'), dict(identity=' '), dict(designation=[]), dict(tax_rate=1.), dict(tax_rate=-0.1),
    dict(designation=[dict(book='deposits', id_prefix='A')]), dict(designation=[dict(book='mbs', id_prefix='')]),
    dict(designation=[dict(book='mbs', id_prefix='ZZ')]), dict(designation=[dict(book='mbs', id_prefix='AFS')] * 2),
    dict(phase_in=[]), dict(phase_in=[dict(label='a', fraction=0.5), dict(label='b', fraction=0.4)]),
    dict(phase_in=[dict(label='a', fraction=0.5), dict(label='a', fraction=0.6)]),
    dict(phase_in=[dict(label='a', fraction=1.2)]), dict(unknown=1), dict(opening_excluded_aoci=float('nan')),
    dict(limit=dict(applicability='internal_limit', min_cet1_ratio_pct=None)),
    dict(limit=dict(applicability='not_applicable', min_cet1_ratio_pct=8.)),
    dict(limit=dict(applicability='regulatory', min_cet1_ratio_pct=8.))])
def test_malformed_policies_and_unmatched_designations_are_rejected(changes):
    with pytest.raises(ValueError):
        call(policy(**changes))


@pytest.mark.parametrize('kwargs', [
    dict(capital=CAPITAL | dict(rwa=0.)), dict(capital=CAPITAL | dict(cet1=float('inf'))),
    dict(outcomes=[dict(name='base', prices=[1.] * 4, unavailable=None)]),
    dict(outcomes=[dict(name='up', prices=[1.] * 3, unavailable=None)]),
    dict(outcomes=[dict(name='up', prices=[1.] * 4, unavailable='also a reason')]),
    dict(outcomes=[dict(name='up', prices=None, unavailable=None)]),
    dict(outcomes=[OUTCOMES[0], OUTCOMES[0]])])
def test_inconsistent_capital_or_outcomes_are_rejected(kwargs):
    with pytest.raises(ValueError):
        call(policy(), **kwargs)


@pytest.fixture(scope='module')
def inputs():
    bs = demo.model_balance_sheet(scale=.001, basis='amortized_cost', include_markets_bs=True)
    mbs = bs['mbs']
    bs['mbs'] = pl.concat([mbs.filter(pl.col('cusip').str.starts_with(prefix)).head(2) for prefix in ('AFS', 'HTM')])
    for key in ('loans', 'debt', 'deposits', 'cds'):
        bs[key] = bs[key].head(3)
    return bs, *demo.demo_market(), demo.demo_deposit_history()


def test_rate_shock_report_carries_afs_marks_into_cet1(inputs, monkeypatch):
    bs, sr, vp, history = inputs
    shocks = rate_shocks.default_policy() | dict(parallel_bp=[200.], ramp_bp=[200.])
    capital = dict(cet1=6.0e8, rwa=5.0e9, source='supplied')
    p = policy(opening_excluded_aoci=-2.0e6, limit=dict(applicability='internal_limit', min_cet1_ratio_pct=11.9))
    run = lambda **kw: rate_shocks.run_rate_shocks(bs, sr, vp, history, shocks, horizon=12, seed=19, oas_by_book=oas, **kw)
    with run_context(CONFIG):
        oas = calibration.calibrate_books(bs, sr, vp, history, seed=19)
        expected = run(capital_policy=p, capital=capital)['capital']
    monkeypatch.setattr(calibration, 'calibrate_books', forbidden)
    monkeypatch.setattr(aoci_cet1_reference, 'aoci_cet1_report', forbidden)
    for name in ('rate_shock_set', 'rate_shock_report'):
        monkeypatch.setattr(rate_shocks_reference, name, forbidden)
    with run_context(RUST):
        plain = run()
        full = run(capital_policy=p, capital=capital)
        proxied = run(capital_policy=p)['capital']
    actual = full['capital']
    # The capital section is additive: the EVE/NII report is identical with and without it.
    assert 'capital' not in plain and full['rows'].equals(plain['rows']) and full['base_eve'] == plain['base_eve']
    names = ['base', 'parallel_up_200', 'parallel_down_200', 'short_up', 'short_down', 'steepener', 'flattener']
    assert actual['rows']['scenario'].unique(maintain_order=True).to_list() == names     # ramps are income only
    assert actual['afs']['positions'] == 2 and actual['capital']['source'] == 'supplied'
    a = {(r['scenario'], r['step']): r for r in actual['rows'].iter_rows(named=True)}
    e = {(r['scenario'], r['step']): r for r in expected['rows'].iter_rows(named=True)}
    assert a.keys() == e.keys() and len(a) == 21
    scale = actual['afs']['fair_value']
    assert scale == pytest.approx(expected['afs']['fair_value'], rel=1e-7)
    for key, row in e.items():
        for field in ('afs_fair_value_change', 'aoci_change', 'cet1_change'):
            assert abs(a[key][field] - row[field]) <= 1e-7 * scale + 1e-5, (key, field)
        assert a[key]['status'] == row['status'], key
    # Reconcile to marks recomputed here from the revalued AFS positions alone.
    from portfolio_risk.analytics.kpis import parallel_dv01s
    curves = {s['name']: s['swap_rates'] for s in rate_shocks_reference.rate_shock_set(
        shocks, rate_shocks.SWAP_TENORS.tolist(), list(sr))['scenarios'] if s['timing'] != 'ramp'}

    def afs_value(curve):
        valued = {}
        with run_context(RUST):
            parallel_dv01s(bs, pl.Series(curve).to_numpy(), vp, history, seed=19, oas_by_book=oas, valued_books=valued)
        frame = valued['mbs'].filter(pl.col('cusip').str.starts_with('AFS'))
        assert len(frame) == 2
        return math.fsum(b * x / 100 for b, x in zip(frame['current_face'], frame['price']))

    base_value = afs_value(list(sr))
    assert base_value == pytest.approx(scale, rel=1e-13)
    for name in ('parallel_up_200', 'parallel_down_200', 'steepener'):
        change = afs_value(curves[name]) - base_value
        row = a[name, 'full']
        assert row['afs_fair_value_change'] == pytest.approx(change, rel=1e-9, abs=1e-6 * scale * 1e-6)
        assert row['aoci_change'] == pytest.approx(change * 0.75, rel=1e-9)
        assert row['cet1'] == pytest.approx(6.0e8 + (-2.0e6 + change * 0.75), rel=1e-12)
        assert a[name, 'year_1']['cet1_change'] == pytest.approx(0.2 * (-2.0e6 + change * 0.75), rel=1e-9)
    # Rates up lowers AFS value and CET1; rates down raises them. The comparison is not vacuous.
    assert a['parallel_up_200', 'full']['afs_fair_value_change'] < -1e-3 * scale
    assert a['parallel_down_200', 'full']['afs_fair_value_change'] > 1e-3 * scale
    assert a['base', 'full']['cet1_change'] == -2.0e6 and a['base', 'full']['afs_fair_value_change'] == 0.
    assert a['parallel_up_200', 'full']['status'] in ('breach', 'within_limit')
    # Without supplied capital the KPI board proxy is used and labelled; the marks are the same.
    assert proxied['capital']['source'] == 'kpi_proxy' and proxied['capital']['rwa'] > 0
    assert proxied['rows']['afs_fair_value_change'].equals(actual['rows']['afs_fair_value_change'])


def test_a_designated_book_that_is_absent_is_refused(inputs):
    bs, sr, vp, history = inputs
    shocks = rate_shocks.default_policy() | dict(parallel_bp=[200.], ramp_bp=[])
    held = {k: v for k, v in bs.items() if k != 'loans'}
    with run_context(RUST), pytest.raises(ValueError, match='loans book'):
        rate_shocks.run_rate_shocks(held, sr, vp, history, shocks, horizon=12, seed=19, oas_by_book={},
                                    capital_policy=policy(designation=[dict(book='loans', id_prefix='C')]),
                                    capital=CAPITAL)
