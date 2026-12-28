# PRODUCT.md — Keelstone Bank Treasury Platform

## Register

product

## What it is
A balance-sheet analytics workbench for bank Treasury. One Rust-owned
Monte Carlo engine prices the whole bank book (MBS, mortgages, commercial
loans, consumer installment and card, deposits, CDs, money markets,
swaps and swaptions) under fixed base OAS and shared random numbers. On
that one engine the workbench:

- forecasts NII and runs 9Q stress and conditional public-source
  forecasts (Fed stress paths, SEP, Philadelphia and New York Fed);
- reports EVE and NII under standard rate shocks against policy limits;
- computes EVE/duration gap, LCR, NSFR and thirteen capital ratios
  (CET1, Tier 1, total, leverage, SLR, TLAC/LTD, TCE), plus matched-tenor
  FTP and RAROC traced to the loan or cohort;
- replays the book through a daily dated ledger whose journal is
  independently re-verified before publication;
- accounts for formal ASC 815 hedges (fair value, cash flow, portfolio
  layer, net investment, nonfinancial) with assessments, basis and OCI;
- follows a trading book through acquisitions, partial unwinds,
  financing, pledges and margin: when cash and collateral actually
  settle, and what funding is needed before they do;
- makes strategy and optimization interactive. The Strategy Lab and
  Optimizer evaluate prepared coefficients at slider speed. The liquidity
  allocator picks reviewed action packages and validates its choice by
  exact replay.

Python serves the API, storage and independent verification. It does no
production financial calculation. Every result has an immutable input and
artifact identity.

## Supported vs. experimental
A default install admits only the v1 ALM core: mortgages and MBS, indexed
securities, deposits, CDs, wholesale funding and economic swap hedges, with
their risk, earnings, stress, KPI and strategy outputs. The seeded
commercial loan book stays supported in saved-book risk, NII and stress runs;
only the explicit commercial model contracts need the opt-in. Commercial
credit, consumer and card credit, credit-path accounting and formal hedge
accounting contracts are experimental: implemented and tested to their own
stated scope, but refused unless the deployment opts in. Capital and FTP
reports, the liquidity lifecycle service and the embedded analysts are not yet
classified. `docs/supported-scope.md` is the authority; this page describes the
whole product, not what every install offers.

## Who it's for

- **Treasury/ALM strategists**: EVE and NII under scenarios, IRRBB
  outlier monitoring, reinvestment strategy, hedge sizing and swap
  overlays.
- **Liquidity and funding teams**: daily settlement timelines, usable vs.
  restricted cash, facility headroom, collateral and margin. Also funding
  policies whose draw decisions see only information already known, and
  monthly reports that cannot hide an intra-month shortfall.
- **Capital and finance teams**: capital coverage from journal-verified
  trial balances, FTP and profitability with loan lineage, and hedge
  accounting roll-forwards. Every regulatory input that the model does
  not derive is supplied explicitly.
- **ALCO**: shadow prices answer "what does the LCR floor cost in NII?" An
  allocation that cannot meet its cash floor names the binding scenario,
  date and event. Infeasibility is reported as a result, not an error.
- **Model validation**: independent reference replays, explicit
  tolerances and published evidence of what each model has and has not
  proven.

These are quantitative finance professionals working on a dense
keyboard-and-numbers surface, often with the model running live while
they move assumptions and read deltas. The screen is a working surface,
not a presentation.

## Product Purpose
Close the gap between the overnight batch risk run and the strategist's
intuition, without giving up auditability. Treasury teams usually wait
overnight for EVE, NII and regulatory numbers, then cannot trace them
back to a position. Rates Workbench answers the same questions at slider
speed for exploration. It runs the slow, exact work (daily ledgers,
hedge accounting, unwind settlement) as durable jobs that are verified
independently before publication. Success looks like this: a strategist
tests a reinvestment plan in the Optimizer against LCR, NSFR and CET1
floors and reads the shadow price of each binding constraint in seconds.
Separately, a funding desk allocates across partial-unwind packages against
a usable-cash floor and publishes the exact replay; that allocator does not
test regulatory ratios or report shadow prices. Both trust the result
because every simplification, supplied assumption and open validation gate
is disclosed with the output.

## Core user journeys

1. **Home**: the Morning Sheet is an ALCO-ready summary of constraints and
   run notes. The optional Analysts panel (a read-only pilot, off by default)
   reviews completed runs, explains changes and locates jobs, citing the
   evidence it read. It cannot price, optimize, edit, retry or publish.
2. **Monitor**: Risk Desk (KRD profile, NII forecast) → Stress (9Q rate,
   liquidity, credit and capital) → KPIs (EVE, LCR, NSFR, CET1) →
   Rate Shocks (EVE and NII against policy limits) → Capital & FTP
   (capital coverage, internal funding, profitability).
3. **Scenario analysis**: Market & Scenarios. Define 9Q paths in trader
   terms (10y, 2s10s, spread, vol), or pull research market data and
   public forecasts, then run conditional income and runoff on the saved
   book.
4. **Decide**: sandbox → optimize → validate. Build the unit library once,
   then recalculate every KPI from the sliders. The robust HiGHS
   allocation reports binding constraints and their shadow prices.
5. **Liquidity Lifecycle**: plan full or partial unwinds, offsets and
   refinancings on a saved book. Choose runoff, schedule or funding-policy
   mode. Check the mapping, then read the settlement timeline,
   obligations, collateral, facilities, margin calls and monthly report,
   and allocate across reviewed action packages.
6. **Hedge Accounting**: designate ASC 815 relationships and read the
   assessments and basis/OCI history. These relationships feed treasury
   capital.
7. **Data**: Positions, Tape & Cohorts (loan tapes, cohort accuracy
   audits, tape refresh reconciliation), Book Editor, and Product Models
   (product terms, dated cashflows, state and source evidence).

## Brand Personality
Institutional, precise, candid. Three words: **trustworthy, dense,
unflinching.** The voice is a senior quant explaining their work to a
peer, with no marketing gloss and no reassurance theatre. Numbers are the
hero; the chrome stays quiet so the data carries the signal. The
interface should feel like a professional trading-desk tool: confident in
dark, fast to read, with color used as a semantic signal (price up/down,
binding constraint, refusal) rather than decoration.

## Anti-references

- **Not flashy crypto-retail.** The Aperture Risk palette (DESIGN.md) is a
  near-black canvas, a deep golden-yellow accent and directional
  green/red, but the product is an institutional ALM tool, not a consumer
  exchange. No hype copy, no coin illustrations, no "316M USERS TRUST US"
  stat-callout heroes, no pill CTAs shouting for sign-ups. Yellow is a
  scarce accent for the primary action and a single value claim, never
  decorative voltage.
- **Not generic SaaS-cream dashboards.** No warm near-white canvas, no
  hero-metric template (big gradient number plus supporting stats), no
  identical icon-heading-text card grids.
- **Never silently extrapolates or approves.** The product discloses model
  simplifications at the point of output. A refusal code is a finding,
  never something to hide or retry around. A research method (stylized
  regulatory weights, research-sensitivity IM) is never presented as a
  regulatory, accounting or provider approval.

## Design Principles

1. **Numbers are the hero.** Tabular, monospaced, right-aligned figures,
   with color only as a semantic signal. Chrome recedes so the data reads.
2. **Disclose, don't smooth.** Every simplification, warning, supplied
   assumption and refusal is visible at the point of output, with its fix.
   Honesty is a feature, not a footnote; never trade candor for visual
   tidiness.
3. **Estimate vs. verified is always visible.** Interactive paths (Strategy
   Lab, allocation what-ifs) are labeled estimates from prepared
   coefficients. Published results show their verification and lineage.
   The UI never blurs the two.
4. **Slider speed is the promise.** Interactive recalculation stays
   instant. Never put a pricer, replay or slow engine call behind a
   control that feels live; slow work is a durable job with telemetry.
5. **Density with rhythm.** This is a dense working surface, but spacing
   carries hierarchy. Vary it deliberately so dense never means cramped.
6. **One accent, semantic color.** Yellow is the scarce primary signal;
   green/red are reserved for direction and threshold breaches. Color
   always means something here.

## Honesty principles (product-level)

- Demo data is synthetic and says so. The seeded book is sized to a
  public bank mix; it is not that bank's positions.
- Regulatory weight tables and liquidity ratios are research proxies,
  labeled as seams for internal mappings. A rule that does not apply is
  never reported as passed. Missing requirements or denominators are
  unconfigured, never passes.
- Supplied inputs (eligible capital, RWA, policies, behavioral and credit
  laws) are labeled as supplied, and are not presented as inferred or
  empirically calibrated. Synthetic validation histories do not prove
  observed accuracy.
- Accounting lanes implement stated rules (ASC 815, ASC 320 HTM sales and
  reclassification) as research implementations, not accounting opinions.
- Analyst answers are model-generated commentary on captured evidence, never
  a source of numbers or a verification of them.
- Facility capacity is shown as capacity, not cash. A projection is never
  shown as settlement evidence.
- Open acceptance gates (for example complete 60,000-position joint
  graph/credit/solver/journal acceptance) are stated, not implied closed.

## Accessibility & Inclusion
Target WCAG 2.1 AA. On the near-black canvas, body text must clear 4.5:1
(use the `paper` ramp, not muted gray, for primary reading); large and
secondary text must clear 3:1. Direction is never carried by color alone:
pair green/red with arrows, signs or labels so users with red/green
color-vision deficiency keep the signal. All slider and drag controls
(assumption editors, DragSeries, allocation sliders) need keyboard
equivalents and visible focus rings (yellow `#fcd535`). Honor
`prefers-reduced-motion` for every transition and the memo-rise reveal.

## Roadmap candidates

- Complete 60,000-position joint graph/credit/solver/journal acceptance,
  and saved-book, cohort and strategy adoption of the dated and credit
  lanes.
- A formal ASC 815 lane inside the liquidity lifecycle, and formal hedge
  candidates in allocation.
- Provider IM methods (for example ISDA SIMM) alongside the research method.
- Policies beyond funding: rule-driven purchases, sales and hedge
  rebalancing.
- An interim (report-date) default capital policy, and deferred-tax/AOCI
  treatment beyond the aggregate daily ledger.
- An owner decision on the surfaces not yet classified as supported or
  experimental.
- Behavioral and credit calibration on the bank's own observed histories,
  with chronological holdouts.
- A CVaR objective in the Optimizer.
