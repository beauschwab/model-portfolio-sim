# AFS marks into AOCI and CET1 (`aoci-cet1-1`)

An optional section of the [standard rate shock report](rate-shocks.md). For each
instantaneous scenario it shows how much the available-for-sale (AFS) securities change in
fair value, what that does to accumulated other comprehensive income (AOCI) after tax, and
how much of it reaches CET1 under a supplied election and phase-in schedule.

It is a sensitivity on the saved balance sheet. It is not a regulatory capital calculation,
and it does not implement any proposed or final rule: the election, the schedule, the tax
rate, CET1 and risk-weighted assets are all inputs the bank supplies.

## Inputs

Saved with `PUT /rate-shocks/capital-policy` as `{policy, capital, expected_revision}`;
`GET` returns the saved value. A null `policy` removes the section.

| Field | Meaning |
|---|---|
| `schema` | `aoci-cet1-1` |
| `identity` | name of the reviewed capital treatment these inputs came from; required |
| `designation` | list of `{book, id_prefix}`; a position is AFS when its book matches and its identifier starts with the prefix. Books: `mbs` (by `cusip`), `loans` (by `id`) |
| `tax_rate` | deferred tax rate on the fair-value change, in [0, 1) |
| `opt_out_elected` | true keeps AOCI out of CET1 at every step |
| `phase_in` | ordered list of `{label, fraction}`; fractions in [0, 1], non-decreasing, labels distinct, at most 40 |
| `opening_excluded_aoci` | after-tax AOCI already on the books and left out of the supplied CET1; default 0 |
| `limit` | optional `{applicability, min_cet1_ratio_pct}`; `internal_limit` needs a positive floor, `not_applicable` carries none |
| `capital` | optional `{cet1, rwa}` from the bank's capital report |

Nothing is inferred. A security is AFS only if a designation says so; product type, naming
elsewhere in the workspace and hedge labels are ignored. A designation that matches no
position, or names a book the balance sheet does not hold, is refused.

When `capital` is null the report uses the KPI board's CET1 and risk-weighted assets, which
are a research proxy calibrated to a filing density, and labels the source `kpi_proxy`.
Supplied values are labelled `supplied`.

## Calculation

For the base and for each instantaneous scenario, with the positions unchanged:

1. **Fair-value change** = Σ over AFS positions of balance × (scenario price − base price) / 100.
   Both prices come from the same full revaluation the rate shock report uses: base OAS
   solved once on the base market and held, shared random draws.
2. **Deferred tax change** = −fair-value change × `tax_rate`. A loss creates a deferred tax
   asset. It is disclosed, not posted.
3. **AOCI change** = fair-value change × (1 − `tax_rate`).
4. For each phase-in step, **CET1 change** = fraction × (`opening_excluded_aoci` + AOCI change),
   with the fraction taken as zero when the opt-out is elected. **CET1** = supplied CET1 + CET1
   change, and the **ratio** is CET1 over the supplied risk-weighted assets.

The `base` rows have a zero fair-value change, so they show the opening excluded AOCI alone
moving through the schedule. Ramps are income only and have no rows. A scenario the model
could not value carries its reason and no values.

The phase-in steps are alternative recognition levels of the same instantaneous shock. They
are not a projection through time: there is no pull to par, reinvestment or earnings between
steps.

## Limit status

One status per scenario and step, with the same vocabulary as the rate shock limits:

| Status | Meaning |
|---|---|
| `within_limit` | ratio is at or above `min_cet1_ratio_pct` |
| `breach` | ratio is below it; `headroom_pct` is negative |
| `unavailable` | a limit applies and the scenario could not be valued |
| `not_applicable` | the policy declares the limit not applicable |
| `unconfigured` | no limit was supplied; never a pass |

The section status is the worst of its rows in the order breach, unavailable, within limit,
not applicable, unconfigured. It is separate from the EVE/NII status of the report.

## Not modelled

- Risk-weighted assets are held at the supplied amount.
- Deferred-tax-asset deduction thresholds are not applied to the deferred tax created.
- Held-to-maturity securities, cash-flow-hedge AOCI and hedge offsets to the AFS mark.
- Earnings, dividends and any other capital movement.
- Nine-quarter paths and an optimizer constraint on CET1 including AOCI. Both remain open
  under issue #72.

## Ownership and verification

Rust (`risk::aoci_cet1`, controller op `aoci_cet1_report`) owns the designation match, the
attribution, the phase-in arithmetic and the limit status. Python lines up positions and the
prices the rate shock run already produces. An independent Python reference
(`analytics.aoci_cet1_reference`) is written from this text. Tests compare the two, check
hand-computed values, and reconcile the integrated report to AFS marks recomputed from the
revalued positions. The golden banks carry one row per scenario and step.

The existing ledger policy `deferred-tax-aoci-1` and the treasury bridge `aoci_eligibility`
treatment post or bridge AOCI in a daily journal. This contract reads no journal and posts
nothing; it uses the same after-tax and phase-in convention so the two agree on a common case.
