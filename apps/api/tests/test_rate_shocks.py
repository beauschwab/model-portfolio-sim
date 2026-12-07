"""Standard EVE/NII rate shock report: policy storage, admission and the durable job."""
import time

import pytest
from fastapi.testclient import TestClient

from app import main, store
from test_contracts import skeleton


@pytest.fixture
def client():
    with store._LOCK:
        store.BOOKS.clear()
        store.SCENARIOS.clear()
        store.JOBS.clear()
        store.CACHE.clear()
        store.ASSUMPTIONS.pop('rate_shock_policy', None)
        store.ASSUMPTIONS.pop('aoci_cet1_policy', None)
        store.SETTINGS = main.RiskSettings(n_threads=2, n_paths=33, n_paths_base=35, horizon_months=24)
        store.STATE_META["revision"] = 0
        store._FINGERPRINTS.update(revision=None, inputs={})   # memoised by revision, which this fixture resets
    with TestClient(main.app) as client:
        yield client
    with store._LOCK:
        store.ASSUMPTIONS.pop('rate_shock_policy', None)
        store.ASSUMPTIONS.pop('aoci_cet1_policy', None)


def finished(jid, seconds=180):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        job = store.job_status(jid)
        if job["status"] in ("done", "error"):
            return job
        time.sleep(.02)
    raise AssertionError("job did not finish")


def test_policy_defaults_validation_and_revision(client):
    body = client.get('/rate-shocks/policy').json()
    assert body['configured'] is False and body['schema'] == 'rate-shock-1'
    assert body['policy']['parallel_bp'] == [100, 200, 300, 400] and body['policy']['limits'] == []
    names = [s['name'] for s in body['scenarios']]
    assert len(names) == 14 and names[:2] == ['parallel_up_100', 'parallel_down_100']
    assert {'steepener', 'flattener', 'short_up', 'short_down', 'ramp_up_200', 'ramp_down_200'} <= set(names)
    revision = body['revision']
    policy = body['policy'] | {'parallel_bp': [200], 'floor': 0.0, 'limits': [
        {'metric': 'eve', 'scenario': 'parallel_up_200', 'applicability': 'internal_limit', 'max_decline_pct': 15}]}

    def put(value, expected=revision):
        return client.put('/rate-shocks/policy', json={'policy': value, 'expected_revision': expected})

    assert put(policy, revision + 1).status_code == 409
    # A limit on a scenario the policy no longer produces is refused, not orphaned.
    assert put(policy | {'parallel_bp': [100]}).status_code == 422
    assert put(policy | {'limits': [{'metric': 'eve', 'scenario': 'parallel_up_200'}]}).status_code == 422
    assert put(policy | {'limits': policy['limits'] * 2}).status_code == 422
    assert put(policy | {'parallel_bp': [200, 100]}).status_code == 422
    assert put(policy | {'surprise': 1}).status_code == 422
    assert client.get('/rate-shocks/policy').json()['revision'] == revision
    before = store.input_fingerprints()['nodes']
    assert put(policy).status_code == 200
    after = store.input_fingerprints()['nodes']
    # Saving limits moves only its own input node, so KPIs, NII, risk and stress stay current.
    assert {k for k in after if after[k] != before.get(k)} == {'rate_shock_policy'}
    saved = client.get('/rate-shocks/policy').json()
    assert saved['configured'] is True and saved['revision'] == revision + 1
    assert saved['policy']['limits'][0]['max_decline_pct'] == 15
    assert len(saved['scenarios']) == 8


def test_report_runs_on_the_queued_policy_and_never_passes_without_a_limit(client):
    revision = client.get('/rate-shocks/policy').json()['revision']
    policy = client.get('/rate-shocks/policy').json()['policy'] | {'parallel_bp': [200], 'limits': [
        {'metric': 'eve', 'scenario': 'parallel_up_200', 'applicability': 'internal_limit', 'max_decline_pct': 0.0001},
        {'metric': 'nii_12m', 'scenario': 'parallel_up_200', 'applicability': 'internal_limit', 'max_decline_pct': 99},
        {'metric': 'eve', 'scenario': 'ramp_up_200', 'applicability': 'internal_limit', 'max_decline_pct': 5},
        {'metric': 'nii_24m', 'scenario': 'steepener', 'applicability': 'not_applicable'}]}
    assert client.put('/rate-shocks/policy', json={'policy': policy, 'expected_revision': revision}).status_code == 200
    assert client.post('/rate-shocks/run', json={'expected_revision': revision}).status_code == 409
    response = client.post('/rate-shocks/run', json={'expected_revision': revision + 1})
    assert response.status_code == 200, response.text
    assert response.json()['progress']['plan']['kind'] == 'rate_shocks'
    jid = response.json()['id']
    job = finished(jid)
    assert job['status'] == 'done', job
    result = skeleton(client.get(f'/jobs/{jid}/result').content)
    assert result['schema'] == 'rate-shock-1' and result['revision'] == revision + 1
    assert result['policy'] == client.get('/rate-shocks/policy').json()['policy'] and result['horizon_months'] == 24
    assert result['policy']['parallel_bp'] == [200] and len(result['policy']['limits']) == 4
    assert result['status'] == 'breach'
    assert result['counts'] == {'breach': 1, 'not_applicable': 1, 'unavailable': 1, 'unconfigured': 20, 'within_limit': 1}
    assert set(result['conventions']) >= {'floor', 'eve', 'nii', 'ramp', 'valuation', 'limits'}


CAPITAL_POLICY = {'schema': 'aoci-cet1-1', 'identity': 'alco-2026-q4', 'designation': [{'book': 'mbs', 'id_prefix': 'AFS'}],
                  'tax_rate': 0.25, 'opt_out_elected': False,
                  'phase_in': [{'label': 'year_1', 'fraction': 0.2}, {'label': 'full', 'fraction': 1.0}],
                  'opening_excluded_aoci': -1.0e6, 'limit': {'applicability': 'internal_limit', 'min_cet1_ratio_pct': 99.0}}


def test_capital_policy_validation_storage_and_removal(client):
    body = client.get('/rate-shocks/capital-policy').json()
    assert body == {'schema': 'aoci-cet1-1', 'configured': False, 'revision': body['revision'], 'policy': None, 'capital': None}
    revision = body['revision']

    def put(policy, capital=None, expected=revision):
        return client.put('/rate-shocks/capital-policy', json={'policy': policy, 'capital': capital, 'expected_revision': expected})

    assert put(CAPITAL_POLICY, expected=revision + 1).status_code == 409
    # The engine checks the designation against the saved books: a prefix that matches nothing is refused.
    unmatched = put(CAPITAL_POLICY | {'designation': [{'book': 'mbs', 'id_prefix': 'NO-SUCH'}]})
    assert unmatched.status_code == 422 and 'matches no position' in unmatched.text
    assert put(CAPITAL_POLICY | {'designation': [{'book': 'deposits', 'id_prefix': 'A'}]}).status_code == 422
    assert put(CAPITAL_POLICY | {'tax_rate': 1.0}).status_code == 422
    assert put(CAPITAL_POLICY | {'phase_in': [{'label': 'a', 'fraction': 0.6}, {'label': 'b', 'fraction': 0.5}]}).status_code == 422
    assert put(CAPITAL_POLICY | {'limit': {'applicability': 'internal_limit'}}).status_code == 422
    assert put(CAPITAL_POLICY | {'surprise': 1}).status_code == 422
    assert put(CAPITAL_POLICY, {'cet1': 1.0e9, 'rwa': 0}).status_code == 422
    assert put(None, {'cet1': 1.0e9, 'rwa': 1.0e10}).status_code == 422
    assert client.get('/rate-shocks/capital-policy').json()['revision'] == revision
    before = store.input_fingerprints()['nodes']
    assert put(CAPITAL_POLICY, {'cet1': 1.0e9, 'rwa': 1.0e10}).status_code == 200
    after = store.input_fingerprints()['nodes']
    # Like the shock policy, it moves only the rate shock node, so KPIs, NII, risk and stress stay current.
    assert {k for k in after if after[k] != before.get(k)} == {'rate_shock_policy'}
    saved = client.get('/rate-shocks/capital-policy').json()
    assert saved['configured'] is True and saved['revision'] == revision + 1
    assert saved['policy'] == CAPITAL_POLICY and saved['capital'] == {'cet1': 1.0e9, 'rwa': 1.0e10}
    assert put(None, expected=revision + 1).status_code == 200
    cleared = client.get('/rate-shocks/capital-policy').json()
    assert cleared['configured'] is False and cleared['policy'] is None
    # Removing it restores the node hash from before a capital policy existed.
    assert store.input_fingerprints()['nodes']['rate_shock_policy'] == before['rate_shock_policy']


def test_report_carries_the_saved_capital_policy(client):
    revision = client.get('/rate-shocks/policy').json()['revision']
    policy = client.get('/rate-shocks/policy').json()['policy'] | {'parallel_bp': [200], 'ramp_bp': []}
    assert client.put('/rate-shocks/policy', json={'policy': policy, 'expected_revision': revision}).status_code == 200
    assert client.put('/rate-shocks/capital-policy', json={
        'policy': CAPITAL_POLICY, 'capital': {'cet1': 2.0e11, 'rwa': 1.3e12}, 'expected_revision': revision + 1}).status_code == 200
    response = client.post('/rate-shocks/run', json={'expected_revision': revision + 2})
    assert response.status_code == 200, response.text
    job = finished(response.json()['id'])
    assert job['status'] == 'done', job
    result = skeleton(client.get(f"/jobs/{response.json()['id']}/result").content)
    capital = result['capital']
    assert capital['schema'] == 'aoci-cet1-1' and capital['identity'] == 'alco-2026-q4'
    assert capital['capital'] == {'cet1': 2.0e11, 'rwa': 1.3e12, 'cet1_ratio_pct': 2.0e11 / 1.3e12 * 100, 'source': 'supplied'}
    assert capital['afs']['positions'] > 0 and capital['afs']['fair_value'] > 0
    # Seven scenarios (base and six instantaneous) at two steps, every one below a 99% floor.
    assert capital['counts'] == {'breach': 14} and capital['status'] == 'breach'
    assert set(capital['conventions']) >= {'designation', 'tax', 'cet1', 'phase_in', 'not_modelled'}
