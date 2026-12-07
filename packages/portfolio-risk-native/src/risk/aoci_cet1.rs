//! AFS fair-value change by rate scenario, after tax, into CET1 (`aoci-cet1-1`).
//!
//! The AFS designation, tax rate, opt-out election, phase-in schedule, CET1 and risk-weighted
//! assets are supplied policy inputs. Scenario prices come from the caller's full revaluation at
//! fixed base OAS on shared draws; this module only attributes the designated positions' value
//! change to AOCI and CET1. It posts nothing and re-estimates no regulatory input.
use crate::market::lifecycle::finite;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeSet;

pub const SCHEMA: &str = "aoci-cet1-1";
const BOOKS: [&str; 2] = ["mbs", "loans"];

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Designation {
    pub book: String,
    /// Positions whose identifier starts with this text are available-for-sale.
    pub id_prefix: String,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Step {
    pub label: String,
    /// Share of AOCI recognised in CET1 at this step of the schedule.
    pub fraction: f64,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Limit {
    /// `internal_limit` or `not_applicable`; no limit is `unconfigured`.
    pub applicability: String,
    pub min_cet1_ratio_pct: Option<f64>,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    pub schema: String,
    /// Name of the reviewed capital treatment these inputs came from.
    pub identity: String,
    pub designation: Vec<Designation>,
    /// Deferred tax rate applied to the fair-value change.
    pub tax_rate: f64,
    /// An elected opt-out keeps AOCI out of CET1 at every step.
    pub opt_out_elected: bool,
    pub phase_in: Vec<Step>,
    /// After-tax AOCI already on the books and left out of the supplied CET1.
    #[serde(default)]
    pub opening_excluded_aoci: f64,
    #[serde(default)]
    pub limit: Option<Limit>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Capital {
    pub cet1: f64,
    pub rwa: f64,
    /// Where the two amounts came from, for example `supplied` or `kpi_proxy`.
    pub source: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Position {
    pub book: String,
    pub id: String,
    pub balance: f64,
    /// Base price per 100 of balance at fixed base OAS.
    pub base_price: f64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Outcome {
    pub name: String,
    /// Scenario price per 100 for every position, in position order.
    pub prices: Option<Vec<f64>>,
    #[serde(default)]
    pub unavailable: Option<String>,
}

impl Policy {
    fn check(&self) -> Result<(), String> {
        if self.schema != SCHEMA {
            return Err(format!("AOCI capital policy must select {SCHEMA}"));
        }
        if self.identity.trim().is_empty() || self.identity.len() > 128 {
            return Err("a reviewed AOCI capital policy identity is required".into());
        }
        if self.designation.is_empty() || self.designation.len() > 64 {
            return Err("between 1 and 64 AFS designations are required".into());
        }
        let mut seen = BTreeSet::new();
        for d in &self.designation {
            if !BOOKS.contains(&d.book.as_str()) {
                return Err(format!("AFS designation book {} is not supported", d.book));
            }
            if d.id_prefix.is_empty() || d.id_prefix.len() > 64 {
                return Err("an AFS designation needs an identifier prefix".into());
            }
            if !seen.insert((d.book.as_str(), d.id_prefix.as_str())) {
                return Err("duplicate AFS designation".into());
            }
        }
        finite(&[self.tax_rate, self.opening_excluded_aoci])?;
        if !(0. ..1.).contains(&self.tax_rate) {
            return Err("AOCI deferred tax rate must be in [0,1)".into());
        }
        if self.phase_in.is_empty() || self.phase_in.len() > 40 {
            return Err("between 1 and 40 phase-in steps are required".into());
        }
        let mut labels = BTreeSet::new();
        let mut last = 0.;
        for step in &self.phase_in {
            finite(&[step.fraction])?;
            if step.label.is_empty() || step.label.len() > 64 || !labels.insert(step.label.as_str())
            {
                return Err("phase-in steps need distinct labels".into());
            }
            if !(0. ..=1.).contains(&step.fraction) || step.fraction < last {
                return Err("phase-in fractions must be non-decreasing within [0,1]".into());
            }
            last = step.fraction;
        }
        if let Some(limit) = &self.limit {
            match (limit.applicability.as_str(), limit.min_cet1_ratio_pct) {
                ("internal_limit", Some(v)) if v.is_finite() && v > 0. && v <= 100. => {}
                ("not_applicable", None) => {}
                ("internal_limit", _) => {
                    return Err("an internal limit requires a positive min_cet1_ratio_pct".into())
                }
                ("not_applicable", _) => {
                    return Err("a not_applicable entry must not carry a limit".into())
                }
                _ => return Err("applicability must be internal_limit or not_applicable".into()),
            }
        }
        Ok(())
    }

    fn designated(&self, position: &Position) -> bool {
        self.designation
            .iter()
            .any(|d| d.book == position.book && position.id.starts_with(&d.id_prefix))
    }
}

/// A breach outranks unavailable inputs, which outrank a pass; no limit is never a pass.
fn status(limit: Option<&Limit>, ratio: Option<f64>) -> (&'static str, Option<f64>) {
    let Some(limit) = limit else {
        return ("unconfigured", None);
    };
    if limit.applicability != "internal_limit" {
        return ("not_applicable", None);
    }
    let min = limit.min_cet1_ratio_pct.unwrap_or(f64::NAN);
    match ratio {
        None => ("unavailable", None),
        Some(r) if r < min => ("breach", Some(r - min)),
        Some(r) => ("within_limit", Some(r - min)),
    }
}

pub fn report(
    policy: &Policy,
    capital: &Capital,
    positions: &[Position],
    outcomes: &[Outcome],
) -> Result<Value, String> {
    policy.check()?;
    finite(&[capital.cet1, capital.rwa])?;
    if capital.rwa <= 0. || capital.source.is_empty() {
        return Err("positive risk-weighted assets and a capital source are required".into());
    }
    if positions.len() > 2_000_000 || outcomes.len() > 64 {
        return Err("AOCI capital report input is too large".into());
    }
    let mut afs = Vec::new();
    for (index, p) in positions.iter().enumerate() {
        finite(&[p.balance, p.base_price])?;
        if policy.designated(p) {
            afs.push(index);
        }
    }
    for d in &policy.designation {
        if !positions
            .iter()
            .any(|p| p.book == d.book && p.id.starts_with(&d.id_prefix))
        {
            return Err(format!(
                "AFS designation {}:{} matches no position",
                d.book, d.id_prefix
            ));
        }
    }
    let balance: f64 = afs.iter().map(|i| positions[*i].balance).sum();
    let fair_value: f64 = afs
        .iter()
        .map(|i| positions[*i].balance * positions[*i].base_price / 100.)
        .sum();
    let base_ratio = capital.cet1 / capital.rwa * 100.;
    let limit = policy.limit.as_ref();
    let mut rows = Vec::new();
    let mut counts = std::collections::BTreeMap::new();
    let mut names = BTreeSet::new();
    let base = Outcome {
        name: "base".into(),
        prices: Some(positions.iter().map(|p| p.base_price).collect()),
        unavailable: None,
    };
    for outcome in std::iter::once(&base).chain(outcomes) {
        if outcome.name.is_empty() || !names.insert(outcome.name.as_str()) {
            return Err("AOCI capital outcomes need distinct names; base is reserved".into());
        }
        let change = match (&outcome.prices, &outcome.unavailable) {
            (Some(prices), None) => {
                finite(prices)?;
                if prices.len() != positions.len() {
                    return Err("scenario prices must cover every position in order".into());
                }
                Some(
                    afs.iter()
                        .map(|i| positions[*i].balance * (prices[*i] - positions[*i].base_price))
                        .sum::<f64>()
                        / 100.,
                )
            }
            (None, Some(reason)) if !reason.is_empty() => None,
            _ => return Err("a scenario carries either prices or a reason, not both".into()),
        };
        // A fair-value loss creates a deferred tax asset; AOCI moves by the after-tax amount.
        let deferred_tax = change.map(|c| -c * policy.tax_rate);
        let aoci = change.map(|c| c * (1. - policy.tax_rate));
        for step in &policy.phase_in {
            let fraction = if policy.opt_out_elected {
                0.
            } else {
                step.fraction
            };
            let cet1_change = aoci.map(|a| fraction * (policy.opening_excluded_aoci + a));
            let cet1 = cet1_change.map(|c| capital.cet1 + c);
            let ratio = cet1.map(|c| c / capital.rwa * 100.);
            let (state, headroom) = status(limit, ratio);
            *counts.entry(state).or_insert(0usize) += 1;
            rows.push(json!({"scenario":outcome.name,"step":step.label,"fraction":fraction,
                "afs_fair_value_change":change,"deferred_tax_change":deferred_tax,"aoci_change":aoci,
                "cet1_change":cet1_change,"cet1":cet1,"cet1_ratio_pct":ratio,
                "ratio_change_bp":ratio.map(|r|(r-base_ratio)*100.),
                "applicability":limit.map_or("unconfigured",|l|l.applicability.as_str()),
                "min_cet1_ratio_pct":limit.and_then(|l|l.min_cet1_ratio_pct),"headroom_pct":headroom,
                "status":state,"unavailable_reason":outcome.unavailable}));
        }
    }
    let count = |key: &str| counts.get(key).copied().unwrap_or(0);
    let overall = if count("breach") > 0 {
        "breach"
    } else if count("unavailable") > 0 {
        "unavailable"
    } else if count("within_limit") > 0 {
        "within_limit"
    } else if count("not_applicable") > 0 {
        "not_applicable"
    } else {
        "unconfigured"
    };
    Ok(
        json!({"schema":SCHEMA,"identity":policy.identity,"status":overall,"counts":counts,"rows":rows,
        "afs":{"positions":afs.len(),"balance":balance,"fair_value":fair_value},
        "capital":{"cet1":capital.cet1,"rwa":capital.rwa,"cet1_ratio_pct":base_ratio,"source":capital.source},
        "conventions":conventions(policy)}),
    )
}

fn conventions(policy: &Policy) -> Value {
    json!({
        "designation":"only positions matching a supplied book and identifier prefix are available-for-sale; nothing is inferred from names or products",
        "fair_value":"scenario price less base price on the unchanged position, both at the fixed base OAS on shared draws",
        "tax":format!("AOCI moves by the fair-value change x (1 - {}); the deferred tax is disclosed and not posted",policy.tax_rate),
        "cet1":if policy.opt_out_elected {
            "the opt-out is elected: AOCI is excluded from CET1 at every step".to_string()
        } else {
            "CET1 = supplied CET1 + step fraction x (opening excluded AOCI + scenario AOCI change)".to_string()
        },
        "phase_in":"the schedule is a supplied assumption, not a rule; steps are alternative recognition levels of the same instantaneous shock, not a projection through time",
        "not_modelled":"risk-weighted assets are unchanged; deferred-tax-asset deduction thresholds, held-to-maturity securities, cash-flow-hedge AOCI, hedge offsets and earnings are not included",
        "limits":"a limit is the lowest permitted CET1 ratio; no configured limit is never a pass",
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn policy(extra: Value) -> Policy {
        let mut value = json!({"schema":SCHEMA,"identity":"board-2026","designation":[{"book":"mbs","id_prefix":"AFS"}],
            "tax_rate":0.25,"opt_out_elected":false,
            "phase_in":[{"label":"year_1","fraction":0.2},{"label":"full","fraction":1.0}],
            "opening_excluded_aoci":-40.,
            "limit":{"applicability":"internal_limit","min_cet1_ratio_pct":9.0}});
        for (k, v) in extra.as_object().unwrap() {
            value[k] = v.clone();
        }
        serde_json::from_value(value).unwrap()
    }

    fn positions() -> Vec<Position> {
        serde_json::from_value(json!([
            {"book":"mbs","id":"AFS1","balance":1000.,"base_price":100.},
            {"book":"mbs","id":"HTM1","balance":5000.,"base_price":90.},
            {"book":"mbs","id":"AFS2","balance":2000.,"base_price":95.},
            {"book":"loans","id":"AFS9","balance":700.,"base_price":100.}]))
        .unwrap()
    }

    fn capital() -> Capital {
        Capital {
            cet1: 1000.,
            rwa: 10000.,
            source: "supplied".into(),
        }
    }

    fn outcome(name: &str, prices: [f64; 4]) -> Outcome {
        Outcome {
            name: name.into(),
            prices: Some(prices.to_vec()),
            unavailable: None,
        }
    }

    #[test]
    fn hand_computed_shock_reaches_cet1_through_tax_and_phase_in() {
        // AFS1 loses 10 points on 1000, AFS2 loses 5 points on 2000: -200. HTM and loans are ignored.
        let out = report(
            &policy(json!({})),
            &capital(),
            &positions(),
            &[outcome("up", [90., 50., 90., 10.])],
        )
        .unwrap();
        assert_eq!(out["afs"]["positions"], 2);
        assert_eq!(out["afs"]["fair_value"], 2900.);
        let row = |scenario: &str, step: &str| {
            out["rows"]
                .as_array()
                .unwrap()
                .iter()
                .find(|r| r["scenario"] == scenario && r["step"] == step)
                .unwrap()
                .clone()
        };
        let full = row("up", "full");
        assert_eq!(full["afs_fair_value_change"], -200.);
        assert_eq!(full["deferred_tax_change"], 50.);
        assert_eq!(full["aoci_change"], -150.);
        assert_eq!(full["cet1_change"], -190.);
        assert_eq!(full["cet1"], 810.);
        assert!((full["cet1_ratio_pct"].as_f64().unwrap() - 8.1).abs() < 1e-12);
        assert_eq!(full["status"], "breach");
        let first = row("up", "year_1");
        assert!((first["cet1_change"].as_f64().unwrap() + 38.).abs() < 1e-12);
        assert_eq!(first["status"], "within_limit");
        // The base rows show the opening stock alone moving through the schedule.
        assert_eq!(row("base", "full")["cet1_change"], -40.);
        assert_eq!(row("base", "full")["afs_fair_value_change"], 0.);
        assert_eq!(out["status"], "breach");
    }

    #[test]
    fn opt_out_keeps_cet1_unchanged_and_no_limit_is_never_a_pass() {
        let out = report(
            &policy(json!({"opt_out_elected":true,"limit":null})),
            &capital(),
            &positions(),
            &[outcome("up", [90., 50., 90., 10.])],
        )
        .unwrap();
        for row in out["rows"].as_array().unwrap() {
            assert_eq!(row["cet1_change"], 0.);
            assert_eq!(row["status"], "unconfigured");
        }
        assert_eq!(out["rows"][2]["aoci_change"], -150.);
        assert_eq!(out["status"], "unconfigured");
    }

    #[test]
    fn unavailable_scenarios_and_bad_inputs_are_not_valued() {
        let missing = Outcome {
            name: "down".into(),
            prices: None,
            unavailable: Some("outside the model domain".into()),
        };
        let out = report(&policy(json!({})), &capital(), &positions(), &[missing]).unwrap();
        let row = &out["rows"][2];
        assert!(row["cet1"].is_null() && row["afs_fair_value_change"].is_null());
        assert_eq!(row["status"], "unavailable");
        assert_eq!(out["status"], "unavailable");

        let refused =
            |p: Policy, o: Vec<Outcome>| report(&p, &capital(), &positions(), &o).is_err();
        assert!(refused(
            policy(json!({"designation":[{"book":"mbs","id_prefix":"ZZ"}]})),
            vec![]
        ));
        assert!(refused(
            policy(json!({"designation":[{"book":"deposits","id_prefix":"A"}]})),
            vec![]
        ));
        assert!(refused(policy(json!({"tax_rate":1.0})), vec![]));
        assert!(refused(
            policy(json!({"phase_in":[{"label":"a","fraction":0.5},{"label":"b","fraction":0.4}]})),
            vec![]
        ));
        assert!(refused(policy(json!({"identity":" "})), vec![]));
        assert!(refused(
            policy(json!({})),
            vec![Outcome {
                name: "short".into(),
                prices: Some(vec![1., 2.]),
                unavailable: None
            }]
        ));
        assert!(refused(
            policy(json!({})),
            vec![outcome("base", [1., 2., 3., 4.])]
        ));
        assert!(refused(
            policy(json!({"limit":{"applicability":"internal_limit","min_cet1_ratio_pct":null}})),
            vec![]
        ));
    }
}
