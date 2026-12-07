/** Standard EVE/NII rate shock report (`rate-shock-1`): one row per scenario,
 * limit status per metric, and the policy that defines both. */
import { useEffect, useMemo, useRef, useState } from "react";
import { api, awaitJob, errorText, fmt$, rowsOf, type AociCet1Policy, type RateShockPolicy, type RateShockResult, type Row, type SuppliedCapital } from "../lib/api";
import { useEngineData } from "../lib/engine";
import { Badge, Button, Card, CardBody, CardHeader, InfoPop, Spinner, type Tone } from "../components/ui";

const METRICS = [["eve", "EVE"], ["nii_12m", "NII 12m"], ["nii_24m", "NII 24m"]] as const;
const STATUS: Record<string, { tone: Tone; label: string }> = {
  within_limit: { tone: "up", label: "Within limit" },
  breach: { tone: "danger", label: "Breach" },
  unavailable: { tone: "warning", label: "Unavailable" },
  not_applicable: { tone: "neutral", label: "Not applicable" },
  unconfigured: { tone: "neutral", label: "No limit set" },
};
const pct = (v: unknown) => typeof v === "number" ? `${v >= 0 ? "+" : ""}${v.toFixed(2)}%` : "—";
const money = (v: unknown) => typeof v === "number" ? fmt$(v) : "—";
const title = (name: string) => name.replaceAll("_", " ").replace(/(\d+)p(\d+)/, "$1.$2").replace(/ (\d[\d.]*)$/, " $1 bp");

// Shown until a capital policy is saved. Every value is an example to replace, not a default treatment.
const CAPITAL_EXAMPLE = {
  policy: { schema: "aoci-cet1-1", identity: "name of the reviewed treatment", designation: [{ book: "mbs", id_prefix: "AFS" }], tax_rate: 0.25,
    opt_out_elected: false, phase_in: [{ label: "year_1", fraction: 0.2 }, { label: "year_3", fraction: 0.6 }, { label: "full", fraction: 1 }],
    opening_excluded_aoci: 0, limit: null },
  capital: null,
};
const ratio = (v: unknown) => typeof v === "number" ? `${v.toFixed(2)}%` : "—";
const bp = (v: unknown) => typeof v === "number" ? `${v >= 0 ? "+" : ""}${v.toFixed(0)} bp` : "—";

function download(rows: Row[], columns: string[]) {
  const csv = [columns, ...rows.map(r => columns.map(c => r[c] ?? ""))]
    .map(row => row.map(v => {
      const cell = typeof v === "string" && /^[=+@-]/.test(v) ? `'${v}` : String(v);
      return `"${cell.replaceAll('"', '""')}"`;
    }).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a"); link.href = url; link.download = "rate-shocks.csv"; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export default function RateShocks() {
  const { revision } = useEngineData();
  const [policy, setPolicy] = useState<RateShockPolicy | null>(null);
  const [draft, setDraft] = useState("");
  const [result, setResult] = useState<{ data: RateShockResult; revision: number } | null>(null);
  const [stage, setStage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [capital, setCapital] = useState<{ text: string; revision: number; configured: boolean } | null>(null);
  const [capitalDraft, setCapitalDraft] = useState("");
  const [capitalSaved, setCapitalSaved] = useState<string | null>(null);

  // The saved policy the draft was seeded from and the workspace revision it was read at. A refresh
  // replaces the draft only while it has no unsaved edits (a cleared draft counts as an edit). Under
  // unsaved edits the base advances only if the saved policy is unchanged, so saving a draft written
  // against a policy that changed elsewhere is a 409 conflict, never a silent overwrite.
  const base = useRef<{ text: string; revision: number } | null>(null);
  const latest = useRef(draft);
  latest.current = draft;

  useEffect(() => {
    let live = true;
    api.rateShockPolicy().then(p => {
      if (!live) return;
      const text = JSON.stringify(p.policy, null, 2);
      const prev = base.current;
      setPolicy(p.policy);
      if (prev === null || latest.current === prev.text) {
        setDraft(text);
        base.current = { text, revision: p.revision };
      } else if (text === prev.text) {
        base.current = { text, revision: p.revision };
      }
    }).catch(e => live && setError(errorText(e)));
    return () => { live = false; };
  }, [revision]);

  // Same rule as the shock policy: a refresh never replaces unsaved edits, and a draft written against
  // a policy that changed elsewhere saves against the revision it was read at, so it conflicts.
  const latestCapital = useRef(capitalDraft);
  latestCapital.current = capitalDraft;
  const capitalBase = useRef<string | null>(null);
  useEffect(() => {
    let live = true;
    api.capitalPolicy().then(p => {
      if (!live) return;
      const text = JSON.stringify(p.configured ? { policy: p.policy, capital: p.capital } : CAPITAL_EXAMPLE, null, 2);
      const prev = capitalBase.current;
      if (prev === null || latestCapital.current === prev) {
        setCapitalDraft(text);
        capitalBase.current = text;
        setCapital({ text, revision: p.revision, configured: p.configured });
      } else if (text === prev) {
        setCapital({ text, revision: p.revision, configured: p.configured });
      }
    }).catch(e => live && setError(errorText(e)));
    return () => { live = false; };
  }, [revision]);

  async function saveCapital(remove: boolean) {
    setError(null); setCapitalSaved(null);
    try {
      const body = remove ? { policy: null, capital: null } : JSON.parse(capitalDraft) as { policy: AociCet1Policy; capital: SuppliedCapital | null };
      const res = await api.putCapitalPolicy({ policy: body.policy ?? null, capital: body.capital ?? null }, capital?.revision ?? revision);
      const text = remove ? JSON.stringify(CAPITAL_EXAMPLE, null, 2) : capitalDraft;
      if (remove) setCapitalDraft(text);
      capitalBase.current = text;
      setCapital({ text, revision: res.revision, configured: !remove });
      setCapitalSaved(remove ? "Capital treatment removed." : "Capital treatment saved. Run the report again to apply it.");
    } catch (e) { setError(errorText(e)); }
  }

  async function run() {
    setError(null); setStage("Queued");
    try {
      const job = await awaitJob((await api.runRateShocks(revision)).id, s => setStage(s.progress?.stage ?? s.status));
      if (job.status === "error") throw new Error(job.detail ?? "The rate shock report did not compute.");
      setResult({ data: job.result as RateShockResult, revision });
    } catch (e) { setError(errorText(e)); } finally { setStage(null); }
  }

  async function save() {
    setError(null); setSaved(null);
    try {
      const res = await api.putRateShockPolicy(JSON.parse(draft) as RateShockPolicy, base.current?.revision ?? revision);
      base.current = { text: draft, revision: res.revision };
      setSaved("Policy saved. Run the report again to apply it.");
    } catch (e) { setError(errorText(e)); }
  }

  const rows = useMemo(() => result ? rowsOf<Row>(result.data.rows) : [], [result]);
  const scenarios = useMemo(() => [...new Set(rows.map(r => String(r.scenario)))], [rows]);
  const cell = (scenario: string, metric: string) => rows.find(r => r.scenario === scenario && r.metric === metric);
  const capitalRows = useMemo(() => result?.data.capital ? rowsOf<Row>(result.data.capital.rows) : [], [result]);
  const steps = useMemo(() => [...new Set(capitalRows.map(r => String(r.step)))], [capitalRows]);
  const capitalScenarios = useMemo(() => [...new Set(capitalRows.map(r => String(r.scenario)))], [capitalRows]);
  const capitalCell = (scenario: string, step: string) => capitalRows.find(r => r.scenario === scenario && r.step === step);
  const stale = !!result && result.revision !== revision;
  const overall = result ? STATUS[result.data.status] ?? STATUS.unconfigured : null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={run} disabled={!!stage}>{stage ? "Running…" : "Run rate shocks"}</Button>
        {stage && <span className="flex items-center gap-2 text-sm text-paper-dim"><Spinner />{stage}</span>}
        {overall && <Badge tone={overall.tone} dot>{overall.label}</Badge>}
        {stale && <Badge tone="warning">Inputs changed since this run</Badge>}
        <Button variant="secondary" disabled={!rows.length}
          onClick={() => download(rows, ["scenario", "metric", "base", "value", "delta", "delta_pct", "applicability", "max_decline_pct", "headroom_pct", "status", "unavailable_reason"])}>
          Export CSV
        </Button>
        <p className="text-xs text-paper-faint">Full revaluation at fixed base OAS on shared draws. Ramps are income only.</p>
      </div>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}

      {result && (
        <Card className={stale ? "opacity-60 transition-opacity duration-base" : undefined}>
          <CardHeader title="EVE and NII by scenario" sub={`Base EVE ${money(result.data.base_eve)} including hedges ${money(result.data.base_hedge_value)} · ${result.data.horizon_months}-month projection · change as % of base`}
            right={<InfoPop width="20rem">{Object.values(result.data.conventions).map((c, i) => <p key={i} className="mb-1.5 last:mb-0">{c}</p>)}</InfoPop>} />
          <CardBody className="p-0">
            <div className="overflow-x-auto">
              <table aria-label="Rate shock report" className="w-full text-left text-sm num">
                <thead><tr className="text-xs text-paper-faint">
                  <th className="border-b border-line px-3 py-2 font-medium">Scenario</th>
                  {METRICS.map(([key, label]) => <th key={key} colSpan={3} className="border-b border-l border-line px-3 py-2 font-medium">{label}</th>)}
                </tr><tr className="text-xs text-paper-faint">
                  <th className="border-b border-line px-3 py-1.5" />
                  {METRICS.map(([key]) => [
                    <th key={`${key}-d`} className="border-b border-l border-line px-3 py-1.5 text-right font-medium">Change</th>,
                    <th key={`${key}-p`} className="border-b border-line px-3 py-1.5 text-right font-medium">%</th>,
                    <th key={`${key}-s`} className="border-b border-line px-3 py-1.5 font-medium">Limit</th>,
                  ])}
                </tr></thead>
                <tbody>{scenarios.map(name => (
                  <tr key={name}>
                    <td className="whitespace-nowrap border-b border-line/50 px-3 py-1.5">{title(name)}</td>
                    {METRICS.map(([key]) => {
                      const r = cell(name, key);
                      const status = STATUS[String(r?.status)] ?? STATUS.unconfigured;
                      const limit = typeof r?.max_decline_pct === "number" ? ` −${r.max_decline_pct}%` : "";
                      return [
                        <td key={`${key}-d`} className="whitespace-nowrap border-b border-l border-line/50 px-3 py-1.5 text-right">{money(r?.delta)}</td>,
                        <td key={`${key}-p`} className="whitespace-nowrap border-b border-line/50 px-3 py-1.5 text-right">{pct(r?.delta_pct)}</td>,
                        <td key={`${key}-s`} className="whitespace-nowrap border-b border-line/50 px-3 py-1.5" title={r?.unavailable_reason ? String(r.unavailable_reason) : undefined}>
                          <Badge tone={status.tone}>{status.label}{limit}</Badge></td>,
                      ];
                    })}
                  </tr>))}
                </tbody>
              </table>
            </div>
          </CardBody>
        </Card>
      )}
      {result?.data.capital && (() => {
        const c = result.data.capital;
        const status = STATUS[c.status] ?? STATUS.unconfigured;
        return (
          <Card className={stale ? "opacity-60 transition-opacity duration-base" : undefined}>
            <CardHeader title="AFS marks into CET1"
              sub={`${c.identity} · ${c.afs.positions} AFS positions, fair value ${money(c.afs.fair_value)} · CET1 ${money(c.capital.cet1)} on RWA ${money(c.capital.rwa)} (${ratio(c.capital.cet1_ratio_pct)}, ${c.capital.source === "supplied" ? "supplied" : "research proxy"})`}
              right={<div className="flex items-center gap-2"><Badge tone={status.tone} dot>{status.label}</Badge>
                <InfoPop width="20rem">{Object.values(c.conventions).map((t, i) => <p key={i} className="mb-1.5 last:mb-0">{t}</p>)}</InfoPop></div>} />
            <CardBody className="p-0">
              <div className="overflow-x-auto">
                <table aria-label="AFS marks into CET1" className="w-full text-left text-sm num">
                  <thead><tr className="text-xs text-paper-faint">
                    <th className="border-b border-line px-3 py-2 font-medium">Scenario</th>
                    <th className="border-b border-line px-3 py-2 text-right font-medium">AFS fair value</th>
                    <th className="border-b border-line px-3 py-2 text-right font-medium">AOCI after tax</th>
                    {steps.map(step => <th key={step} colSpan={2} className="border-b border-l border-line px-3 py-2 font-medium">CET1 ratio · {step.replaceAll("_", " ")}</th>)}
                  </tr></thead>
                  <tbody>{capitalScenarios.map(name => {
                    const first = capitalCell(name, steps[0]);
                    return (
                      <tr key={name}>
                        <td className="whitespace-nowrap border-b border-line/50 px-3 py-1.5" title={first?.unavailable_reason ? String(first.unavailable_reason) : undefined}>{title(name)}</td>
                        <td className="whitespace-nowrap border-b border-line/50 px-3 py-1.5 text-right">{money(first?.afs_fair_value_change)}</td>
                        <td className="whitespace-nowrap border-b border-line/50 px-3 py-1.5 text-right">{money(first?.aoci_change)}</td>
                        {steps.map(step => {
                          const r = capitalCell(name, step);
                          const cell = STATUS[String(r?.status)] ?? STATUS.unconfigured;
                          return [
                            <td key={`${step}-r`} className="whitespace-nowrap border-b border-l border-line/50 px-3 py-1.5 text-right">{ratio(r?.cet1_ratio_pct)} <span className="text-paper-faint">{bp(r?.ratio_change_bp)}</span></td>,
                            <td key={`${step}-s`} className="whitespace-nowrap border-b border-line/50 px-3 py-1.5"><Badge tone={cell.tone}>{cell.label}</Badge></td>,
                          ];
                        })}
                      </tr>);
                  })}</tbody>
                </table>
              </div>
            </CardBody>
          </Card>);
      })()}
      {!result && !stage && <p className="text-sm text-paper-faint">No report yet. Run rate shocks to revalue the saved balance sheet under the policy set.</p>}

      <Card>
        <CardHeader title="Shock policy and limits"
          sub="Scenario sizes, floor and board limits. A limit is the largest permitted decline, as % of the base metric. No limit is never a pass." />
        <CardBody className="space-y-2">
          <textarea aria-label="Rate shock policy" spellCheck={false} value={draft} onChange={e => setDraft(e.target.value)}
            className="h-64 w-full rounded border border-line bg-surface p-2 font-mono text-xs" />
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" onClick={save} disabled={!policy || draft === JSON.stringify(policy, null, 2)}>Save policy</Button>
            {saved && <span className="text-sm text-paper-dim">{saved}</span>}
            <span className="text-xs text-paper-faint">Example limit: {`{"metric":"eve","scenario":"parallel_up_200","applicability":"internal_limit","max_decline_pct":15}`}</span>
          </div>
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="AFS designation and CET1 treatment"
          sub="Optional. Which positions are available-for-sale, the tax rate, the AOCI election and phase-in, and CET1 and risk-weighted assets from your capital report. Nothing is inferred; without a saved treatment the report has no capital section." />
        <CardBody className="space-y-2">
          <textarea aria-label="Capital policy" spellCheck={false} value={capitalDraft} onChange={e => setCapitalDraft(e.target.value)}
            className="h-64 w-full rounded border border-line bg-surface p-2 font-mono text-xs" />
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" onClick={() => saveCapital(false)} disabled={!capital || (capital.configured && capitalDraft === capital.text)}>Save capital treatment</Button>
            <Button variant="secondary" onClick={() => saveCapital(true)} disabled={!capital?.configured}>Remove</Button>
            {capitalSaved && <span className="text-sm text-paper-dim">{capitalSaved}</span>}
            {capital && !capital.configured && <span className="text-xs text-paper-faint">Not saved. The text above is an example to edit.</span>}
            <span className="text-xs text-paper-faint">Supplied capital example: {`"capital": {"cet1": 2000000000, "rwa": 16000000000}`}. With null, the KPI research proxy is used and labelled.</span>
          </div>
        </CardBody>
      </Card>
    </div>
  );
}
