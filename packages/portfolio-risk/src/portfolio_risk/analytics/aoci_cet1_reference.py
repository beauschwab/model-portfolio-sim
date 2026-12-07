"""Independent reference for `aoci-cet1-1`.

Written from the contract text in docs/models/aoci-cet1.md, not from the Rust
source. Used only under the explicit Python reference context and by tests.
"""
import math


def _check(policy):
    if policy.get('schema') != 'aoci-cet1-1' or not str(policy.get('identity', '')).strip():
        raise ValueError('AOCI capital policy must select aoci-cet1-1 with a reviewed identity')
    pairs = [(d['book'], d['id_prefix']) for d in policy['designation']]
    if not pairs or len(set(pairs)) != len(pairs) or any(b not in ('mbs', 'loans') or not p for b, p in pairs):
        raise ValueError('invalid AFS designation')
    if not 0 <= policy['tax_rate'] < 1:
        raise ValueError('AOCI deferred tax rate must be in [0,1)')
    fractions = [s['fraction'] for s in policy['phase_in']]
    labels = [s['label'] for s in policy['phase_in']]
    if not fractions or len(set(labels)) != len(labels) or fractions != sorted(fractions) or min(fractions) < 0 or max(fractions) > 1:
        raise ValueError('invalid phase-in schedule')
    limit = policy.get('limit')
    if limit is not None:
        floor = limit.get('min_cet1_ratio_pct')
        if (limit['applicability'] == 'internal_limit') != (floor is not None) or limit['applicability'] not in (
                'internal_limit', 'not_applicable') or (floor is not None and not 0 < floor <= 100):
            raise ValueError('invalid CET1 limit')


def aoci_cet1_report(policy, capital, positions, outcomes):
    _check(policy)
    if capital['rwa'] <= 0:
        raise ValueError('positive risk-weighted assets are required')
    marks = [(d['book'], d['id_prefix']) for d in policy['designation']]
    chosen = [i for i, p in enumerate(positions) if any(p['book'] == b and p['id'].startswith(x) for b, x in marks)]
    for book, prefix in marks:
        if not any(p['book'] == book and p['id'].startswith(prefix) for p in positions):
            raise ValueError(f'AFS designation {book}:{prefix} matches no position')
    names = ['base'] + [o['name'] for o in outcomes]
    if len(set(names)) != len(names):
        raise ValueError('AOCI capital outcomes need distinct names; base is reserved')
    limit = policy.get('limit')
    opening = policy.get('opening_excluded_aoci', 0.)
    base_ratio = capital['cet1'] / capital['rwa'] * 100
    rows, counts = [], {}
    base = dict(name='base', prices=[p['base_price'] for p in positions], unavailable=None)
    for outcome in [base] + list(outcomes):
        marked = outcome.get('prices')
        reason = outcome.get('unavailable')
        if (marked is None) == (not reason):
            raise ValueError('a scenario carries either prices or a reason, not both')
        if marked is not None and len(marked) != len(positions):
            raise ValueError('scenario prices must cover every position in order')
        change = None if marked is None else math.fsum(
            positions[i]['balance'] * (marked[i] - positions[i]['base_price']) for i in chosen) / 100
        aoci = None if change is None else change * (1 - policy['tax_rate'])
        for step in policy['phase_in']:
            fraction = 0. if policy['opt_out_elected'] else step['fraction']
            moved = None if aoci is None else fraction * (opening + aoci)
            cet1 = None if moved is None else capital['cet1'] + moved
            ratio = None if cet1 is None else cet1 / capital['rwa'] * 100
            headroom = None
            if limit is None:
                status = 'unconfigured'
            elif limit['applicability'] != 'internal_limit':
                status = 'not_applicable'
            elif ratio is None:
                status = 'unavailable'
            else:
                headroom = ratio - limit['min_cet1_ratio_pct']
                status = 'breach' if headroom < 0 else 'within_limit'
            counts[status] = counts.get(status, 0) + 1
            rows.append(dict(scenario=outcome['name'], step=step['label'], fraction=fraction, afs_fair_value_change=change,
                             deferred_tax_change=None if change is None else -change * policy['tax_rate'],
                             aoci_change=aoci, cet1_change=moved, cet1=cet1, cet1_ratio_pct=ratio,
                             ratio_change_bp=None if ratio is None else (ratio - base_ratio) * 100,
                             applicability=limit['applicability'] if limit else 'unconfigured',
                             min_cet1_ratio_pct=limit.get('min_cet1_ratio_pct') if limit else None,
                             headroom_pct=headroom, status=status, unavailable_reason=reason))
    overall = next((s for s in ('breach', 'unavailable', 'within_limit', 'not_applicable') if counts.get(s)), 'unconfigured')
    return dict(schema='aoci-cet1-1', identity=policy['identity'], status=overall, counts=counts, rows=rows,
                afs=dict(positions=len(chosen), balance=math.fsum(positions[i]['balance'] for i in chosen),
                         fair_value=math.fsum(positions[i]['balance'] * positions[i]['base_price'] for i in chosen) / 100),
                capital=dict(cet1=capital['cet1'], rwa=capital['rwa'], cet1_ratio_pct=base_ratio, source=capital['source']),
                conventions={})
