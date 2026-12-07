/** Thin typed client over the FastAPI service (proxied at /api in dev).
 *  Computed polars frames arrive as Apache Arrow IPC (see decodeEnvelope);
 *  scalar/list payloads stay JSON. */
import { DataType, tableFromIPC, type Table } from "apache-arrow";
import type { HttpSettings, HttpMarket, HttpState, HttpJob, HttpStressCapabilities,
  ForecastRequest as HttpForecastRequest, MarketScenario, RunRequest, ModelRunRequest } from './http.generated';

const BASE = "/api";

export type AnalystRole = 'ops' | 'strategy';
export type AnalystWorkflow = 'morning-review' | 'explain-change' | 'job-recovery';
export interface AnalystStatus {
  history_available?: boolean;
  available: boolean; reason: string | null; access: 'read-only'; provider: string | null; model: string | null;
  roles: Record<AnalystRole, string>; workflows: Record<AnalystWorkflow, string>;
}
export interface AnalystEvidence {
  id: string; tool: string; arguments: Record<string, unknown>; result: unknown; sha256: string | null;
}
export type AnalystEvidenceSummary = Pick<AnalystEvidence, 'id' | 'tool' | 'sha256'>;
export interface AnalystTurn {
  id: string; revision: number; workflow: AnalystWorkflow; prompt: string; answer: string;
  status: 'running' | 'done' | 'error' | 'cancelled' | 'interrupted'; detail: string | null;
  evidence: AnalystEvidenceSummary[]; receipt: Record<string, unknown>;
}
export interface AnalystConversation {
  id: string; title: string; role: AnalystRole; turns?: AnalystTurn[];
}
export const analystApi = {
  status: () => j<AnalystStatus>('/analysts/status'),
  list: () => j<AnalystConversation[]>('/analysts/conversations'),
  create: (role: AnalystRole, title: string) => j<AnalystConversation>('/analysts/conversations', {
    method: 'POST', body: JSON.stringify({ role, title }),
  }),
  get: (id: string) => j<AnalystConversation>(`/analysts/conversations/${encodeURIComponent(id)}`),
  evidence: (id: string, evidence: string) => j<AnalystEvidence>(
    `/analysts/conversations/${encodeURIComponent(id)}/evidence/${encodeURIComponent(evidence)}`),
  ask: (id: string, request: { request_id: string; workflow: AnalystWorkflow; prompt: string; expected_revision: number }) =>
    j<AnalystTurn>(`/analysts/conversations/${encodeURIComponent(id)}/turns`, { method: 'POST', body: JSON.stringify(request) }),
  stop: (id: string, turn: string) => j<{ stopped: boolean }>(
    `/analysts/conversations/${encodeURIComponent(id)}/turns/${encodeURIComponent(turn)}/stop`, { method: 'POST' }),
};

export type ModeledFTPSourceKind = 'card_v2' | 'deposit_performing' | 'deposit_portfolio';
export type ModeledFTPSourceMetadata = {
  job_id: string; kind: ModeledFTPSourceKind; status: 'done'; revision: number;
  model_schema: string; scope: string;
  paths: Array<{owner_index:number;run_index:number;path_index:number;position_id:string;run_id:string}>;
  compatibility_metadata_checked:true; source_journal_verified:false;
  capital_ftp_eligible:false; accounting_standard_approval:false;
};

export type { Table };
export type BookName = NonNullable<RunRequest['books']>[number];
export type Row = Record<string, unknown>;
export type PricingOptions = {
  assumption_overrides?: Partial<Record<BookName, Record<string, Record<string, number>>>>;
  spread_overrides_bp?: Partial<Record<BookName, Record<string, number>>>;
  calibration_mode?: 'hold' | 'recalibrate'; include_analytics?: boolean;
  backend?: 'rust'; expected_revision?: number;
};
export type Market = Omit<HttpMarket, 'swap_tenors'> & { swap_tenors: NonNullable<HttpMarket['swap_tenors']> };
export interface ResearchSource { id: string; label: string; provider: string; access: string; use: string; notes: string; configured: boolean }
export interface ResearchSnapshot {
  id: string; dataset: string; as_of: string; fetched_at: string; observation_count: number; warnings: string[];
  curve: { swap_rates: number[]; swap_tenors: number[]; as_of: string; max_zero_error_bp_30y: number; max_df_error_30y: number } | null;
  observations?: { date: string; maturity?: string; series: string; value: number; unit: string; classification: string }[];
  forecast?: { scenarios: string[]; runnable: string[]; periods: string[]; variables: string[]; alignment: string } | null;
}
export type ForecastRequest = Required<HttpForecastRequest>;
export interface ForecastPreview {
  snapshot_id: string; dataset: string; book_as_of: string; source_as_of: string; revision: number;
  start_period: string; horizon_months: number; warnings: string[]; unused_variables: string[];
  coverage: Record<string, { first_month: number; last_month: number; tail_months_in_report: number }>;
  drivers: { month: number; short_rate?: number; policy_rate?: number; rate_10y?: number; mortgage_rate?: number; hpi?: number }[];
}
export interface ForecastResult { monthly: Table; summary: Table; base_summary: Table; runoff: Table; drivers: Table; warnings: string[]; provenance: ForecastPreview }
export interface BalanceStressResult {
  revision: number; model_version: string; specification: Record<string, unknown>; warnings: string[];
  summary: Table; path: Table; ledger: Table; actions: Table; breaches: Table;
  exposures: Table; attribution: Table; reverse_grid: Table;
  journal: Table; trial_balance: Table; funding_claims: Table; accounting_events?: Table;
  validation: { dynamic_validated: boolean; validation_scope: string; ruleset: string; breach_count: number };
}
export type StressCapabilities = HttpStressCapabilities;
export interface PartitionTable {
  format: 'partitioned-parquet'; schema: Record<string, string>; rows: number;
  parts: { rows: number; ref: { key: string; sha256: string; bytes: number; format: string } }[];
}
export interface StressManifest {
  id: string; revision: number; tables: Record<string, PartitionTable>;
  execution: null | { backend: 'python' | 'rust'; model_version: string; binary_sha256: string;
    validation: { journal_replayed: boolean; dynamic_validated?: boolean; journal_rows?: number; gl_keys?: number;
      commercial_source_recomputed?: boolean; raw_graph_units_recomputed?: boolean;
      physical_deposit_portfolio_sources_recomputed?: boolean; original_yield_continuations_recomputed?: boolean; full_unweighted_gross_origins_verified?: boolean; ordered_pooled_same_sim_journal_replayed?: boolean; persisted_partitions_replayed?: boolean; physical_deposit_source_principal_recomputed?: boolean; original_yield_continuation_recomputed?: boolean; gross_origin_rights_reconciled?: boolean; ordered_same_sim_journal_replayed?: boolean; dated_source_reconciled?: boolean; credit_source_reconciled?: boolean; credit_path_source_reconciled?: boolean; physical_consumer_source_recomputed?: boolean; physical_deposit_source_recomputed?: boolean; original_deposit_income_recomputed?: boolean; original_yield_anchors_retained?: boolean; original_yield_revision_recomputed?: boolean; ordered_deposit_journal_recomputed?: boolean; complete_gross_cash_origin_rights_verified?: boolean; driven_credit_source_recomputed?: boolean; producer_empirically_validated?: boolean; native_mortgage_source_recomputed?: boolean; single_daily_gl_verified?: boolean; ordered_mixed_journal_recomputed?: boolean; pending_memo_phase_verified?: boolean; complete_unweighted_tail_verified?: boolean; capital_ftp_eligible?: boolean; closing_capital_eligible?: boolean } };
}
export interface ResultPage { columns: string[]; rows: unknown[][]; offset: number; limit: number; total: number }
export type Scenario = Required<MarketScenario>;
export type Settings = Required<HttpSettings>;
export interface RunPlan {
  kind: string; records: number; records_by_book: Record<string, number>;
  in_scope: number; monte_carlo_paths: number; horizon_months: number;
  rate_shocks_bp: number[]; scenario_path_steps: number; revaluations: number;
  path_evaluations: number; reductions: number; crn_seed: number; note?: string;
  scenario_markets?: number;
}
export type NodeKind = "build" | "branch" | "paths" | "cashflow" | "oas" | "reduce" | "solve";
export type NodeStatus = "pending" | "running" | "done" | "error";
export interface PipelineNode {
  id: string;
  parent: string | null;
  label: string;
  kind: NodeKind;
  status: NodeStatus;
  detail?: string | null;
  stat?: Record<string, number>;
  t0?: number | null;
  t1?: number | null;
}
export interface RunProgress {
  stage?: string; pct?: number; elapsed_s?: number;
  plan?: Partial<RunPlan>;
  stats?: Record<string, number>;
  log?: { t: number; msg: string }[];
  nodes?: PipelineNode[];
}
export type Job = Omit<HttpJob, 'revision' | 'progress'> & {
  revision: number; result?: unknown; progress?: RunProgress | null;
};

async function j<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(BASE + path, { headers: { "Content-Type": "application/json" }, ...init });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  const value = await r.json();
  if ((init?.method === "PUT" || init?.method === "DELETE") && !path.startsWith('/decision/')) window.dispatchEvent(new Event("engine:inputs-changed"));
  return value;
}

// ---- Arrow envelope decoding ------------------------------------------------
/** Decode the ARW1 binary envelope: a JSON skeleton plus N Arrow IPC blobs,
 *  with each {"__arrow__": i} marker rehydrated into the i-th Arrow Table.
 *  Zero-blob payloads (no frames) round-trip as a plain JSON tree. */
export function decodeEnvelope(buf: ArrayBuffer): unknown {
  const u8 = new Uint8Array(buf);
  if (u8[0] !== 0x41 || u8[1] !== 0x52 || u8[2] !== 0x57 || u8[3] !== 0x31)
    throw new Error("bad arrow envelope magic");
  const dv = new DataView(buf);
  let off = 4;
  const skelLen = dv.getUint32(off, true); off += 4;
  const skeleton = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, off, skelLen)));
  off += skelLen;
  const n = dv.getUint32(off, true); off += 4;
  const lens: number[] = [];
  for (let i = 0; i < n; i++) { lens.push(dv.getUint32(off, true)); off += 4; }
  const tables: Table[] = [];
  for (let i = 0; i < n; i++) { tables.push(tableFromIPC(new Uint8Array(buf, off, lens[i]))); off += lens[i]; }
  return rehydrate(skeleton, tables);
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function rehydrate(node: any, tables: Table[]): any {
  if (node && typeof node === "object") {
    if (!Array.isArray(node) && typeof node.__arrow__ === "number") return tables[node.__arrow__];
    if (Array.isArray(node)) return node.map(v => rehydrate(v, tables));
    const out: Record<string, unknown> = {};
    for (const k in node) out[k] = rehydrate(node[k], tables);
    return out;
  }
  return node;
}

/** Arrow date/timestamp cells decode to epoch-ms numbers (or Dates); render
 *  them as ISO yyyy-mm-dd strings to match the prior JSON wire. */
function isoDate(v: unknown): string | null {
  if (v == null) return null;
  const d = v instanceof Date ? v : new Date(Number(v));
  return Number.isNaN(d.getTime()) ? null : d.toISOString().slice(0, 10);
}

/** Materialize an Arrow Table (or pass an existing row array straight through)
 *  into plain row objects for Recharts / DataTable / row-wise consumers.
 *  i64 columns surface as BigInt -> coerced to number; temporal columns ->
 *  ISO date strings. */
export function rowsOf<T = Row>(t: Table | T[]): T[] {
  if (Array.isArray(t)) return t;
  const fields = t.schema.fields;
  const names = fields.map(f => f.name);
  const temporal = new Set(
    fields.filter(f => DataType.isDate(f.type) || DataType.isTimestamp(f.type)).map(f => f.name));
  const rows: T[] = new Array(t.numRows);
  for (let i = 0; i < t.numRows; i++) {
    const src = t.get(i)! as Record<string, unknown>;
    const obj: Record<string, unknown> = {};
    for (const name of names) {
      const v = src[name];
      obj[name] = temporal.has(name) ? isoDate(v) : typeof v === "bigint" ? Number(v) : v;
    }
    rows[i] = obj as T;
  }
  return rows;
}

/** A single numeric column as a JS number[] (BigInt-safe) for aggregation. */
export function colOf(t: Table, name: string): number[] {
  const col = t.getChild(name);
  if (!col) return [];
  const out: number[] = new Array(col.length);
  for (let i = 0; i < col.length; i++) {
    const v = col.get(i);
    out[i] = typeof v === "bigint" ? Number(v) : (v as number);
  }
  return out;
}

async function jArrow(path: string, init?: RequestInit): Promise<unknown> {
  const r = await fetch(BASE + path, init);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return decodeEnvelope(await r.arrayBuffer());
}

export const api = {
  modelContracts: () => j<{schemas:string[];supported:string[];experimental:string[];experimental_enabled:boolean;revision:number;durable:boolean;scope:string}>('/models/contracts'),
  modelExample: (schema:string) => j<{schema_name:string;request:Record<string,unknown>;revision:number;synthetic:boolean}>(`/models/examples/${encodeURIComponent(schema)}`),
  runModel: (request:ModelRunRequest) => j<Job>('/models/runs',{method:'POST',body:JSON.stringify(request)}),
  buildAgedLibrary: (request:ModelRunRequest) => j<Job>('/models/aged-library',{method:'POST',body:JSON.stringify(request)}),
  modelManifest: (id:string) => j<{tables:Record<string,unknown>;execution:null|{schema:string;summary:Record<string,unknown>;scope:string;empirical_validation:boolean;source_verification?:Record<string,boolean>}}>(`/jobs/${encodeURIComponent(id)}/manifest`),
  modeledFTPSourceMetadata: (id:string,kind:ModeledFTPSourceKind) => j<ModeledFTPSourceMetadata>(`/treasury/modeled-product-ftp/sources/${encodeURIComponent(id)}?kind=${kind}`),
  runCompletedModeledProductFTP: (specification:Record<string,unknown>,expected_revision:number) => j<Job>('/treasury/modeled-product-ftp/sources',{method:'POST',body:JSON.stringify({specification,expected_revision})}),
  modeledProductFTPExample: () => j<{specification:Record<string,unknown>;revision:number;durable:boolean}>('/treasury/modeled-product-ftp/example'),
  runModeledProductFTP: (specification:Record<string,unknown>,expected_revision:number) => j<Job>('/treasury/modeled-product-ftp',{method:'POST',body:JSON.stringify({specification,expected_revision})}),
  treasuryExample: () => j<{specification:Record<string,unknown>;revision:number;durable:boolean}>('/treasury/example'),
  treasurySourceTemplate: (id:string,kind:'ledger'|'credit_ledger'|'cashflows') => j<{specification:Record<string,unknown>;revision:number;note:string}>(`/treasury/sources/${encodeURIComponent(id)}/template?kind=${kind}`),
  runTreasuryBridge: (source_job:string,specification:Record<string,unknown>,expected_revision:number) => j<Job>('/treasury/bridges',{method:'POST',body:JSON.stringify({source_job,specification,expected_revision})}),
  runTreasury: (specification:Record<string,unknown>,expected_revision:number) => j<Job>('/treasury/runs', {method:'POST',body:JSON.stringify({specification,expected_revision})}),
  cohortPresets: () => j<{config: Record<string, unknown>; revision: number; durable: boolean; tapes: Record<string,{sha256:string;rows:number;source:string;columns:string[]}>}>('/cohorts/presets'),
  cohortExample: () => j<{csv:string}>('/cohorts/example'),
  importTape: (payload: {name:string;format:string;uri?:string;content_base64?:string}) => j<Job>('/cohorts/imports',{method:'POST',body:JSON.stringify(payload)}),
  adoptTape: (id:string,job_id:string,expected_revision:number) => j<{revision:number}>(`/cohorts/tapes/${encodeURIComponent(id)}`,{method:'PUT',body:JSON.stringify({job_id,expected_revision})}),
  buildCohorts: (payload:{tape_id:string;config:Record<string,unknown>;baseline_job?:string;previous_job?:string;expected_revision:number}) => j<Job>('/cohorts/builds',{method:'POST',body:JSON.stringify(payload)}),
  cohortSummary: (id:string) => j<CohortSummary>(`/cohorts/builds/${id}/summary`),
  cohortLineage: (id:string,filter:{loan_id?:string;cohort_id?:string;offset?:string}) => j<{total:number;rows:Row[]}>(`/cohorts/builds/${id}/lineage?${new URLSearchParams(filter)}`),
  cohortAnalytics: (id:string,products:string[],loan_ids?:string[]) => j<Job>(`/cohorts/builds/${id}/analytics`,{method:'POST',body:JSON.stringify({products,loan_ids})}),
  cohortAttribution: (id:string,analytics_job:string) => j<Job>(`/cohorts/builds/${id}/attribution`,{method:'POST',body:JSON.stringify({analytics_job})}),
  cohortAudit: (id:string,products:string[],tolerances:Record<string,unknown>) => j<Job>(`/cohorts/builds/${id}/audit`,{method:'POST',body:JSON.stringify({products,tolerances})}),
  cohortAuditSummary: (id:string) => j<{summary:{passed:boolean;loans:number;cohorts:number;checks:number;failed_checks:number;failed_cohorts:number}}>(`/cohorts/audits/${id}/summary`),
  publishCohorts: (id:string,products:string[],expected_revision:number,mode='replace_books') => j<{revision:number;books:Record<string,number>}>(`/cohorts/builds/${id}/publish`,{method:'PUT',body:JSON.stringify({products,expected_revision,mode})}),
  cohortTable: (id:string,path:string,offset=0) => j<ResultPage>(`/jobs/${id}/table?${new URLSearchParams({path,offset:String(offset),limit:'100'})}`),
  buildDecision: (expected_revision: number, options: unknown) => j<Job>('/decision/sessions', { method: 'POST', body: JSON.stringify({ expected_revision, options }) }),
  updateDecision: (id: string, request: unknown) => j<Job>(`/decision/sessions/${id}/update`, { method: 'POST', body: JSON.stringify(request) }),
  evaluateDecision: (id: string, request: unknown) => j<DecisionEvaluation>(`/decision/sessions/${id}/eval`, { method: 'POST', body: JSON.stringify(request) }),
  closeDecision: (id: string) => j(`/decision/sessions/${id}`, { method: 'DELETE' }),
  state: () => j<HttpState>("/state"),
  optimize: (options: unknown) => j<Job>("/optimize", { method: "POST", body: JSON.stringify(options) }),
  books: () => j<Record<string, { positions: number; balance: number }>>("/books"),
  book: (n: BookName) => jArrow(`/books/${n}`) as Promise<Table>,
  putBook: (n: BookName, rows: Row[]) => j(`/books/${n}`, { method: "PUT", body: JSON.stringify(rows) }),
  market: () => j<Market>("/market"),
  putMarket: (m: Partial<Market>) => j("/market", { method: "PUT", body: JSON.stringify(m) }),
  researchSources: () => j<ResearchSource[]>("/market-data/sources"),
  researchSnapshots: () => j<ResearchSnapshot[]>("/market-data/snapshots"),
  researchSnapshot: (id: string) => j<ResearchSnapshot>(`/market-data/snapshots/${id}?limit=25`),
  fetchResearch: (request: { dataset: string; as_of: string; start: string; identifier: string; series: string[] }) =>
    j<Job>("/market-data/fetch", { method: "POST", body: JSON.stringify(request) }),
  importResearch: (request: unknown) => j<ResearchSnapshot>("/market-data/import", { method: "POST", body: JSON.stringify(request) }),
  applyResearchCurve: (snapshot_id: string, expected_revision: number) => j<Market>("/market-data/active-curve", {
    method: "PUT", body: JSON.stringify({ snapshot_id, expected_revision }),
  }),
  previewForecast: (request: ForecastRequest) => j<ForecastPreview>("/forecasts/preview", { method: "POST", body: JSON.stringify(request) }),
  runForecast: (request: ForecastRequest) => j<Job>("/forecasts/run", { method: "POST", body: JSON.stringify(request) }),
  balanceStressExample: () => j<{ specification: Record<string, unknown>; contract: Record<string, unknown>; revision: number }>("/balance-stress/example"),
  stressCapabilities: () => j<StressCapabilities>('/balance-stress/capabilities'),
  runStreamedStress: (specification: Record<string, unknown>, expected_revision: number, backend: 'rust', large_book: boolean) =>
    j<Job>('/balance-stress/stream', { method: 'POST', body: JSON.stringify({ specification, expected_revision, backend, large_book }) }),
  datedStressExample: () => j<{ specification: Record<string, unknown>; revision: number; scope: string }>('/balance-stress/dated/example'),
  runDatedStress: (specification: Record<string, unknown>, expected_revision: number, large_book: boolean) =>
    j<Job>('/balance-stress/dated', { method: 'POST', body: JSON.stringify({ specification, expected_revision, large_book }) }),
  creditStressExample: () => j<{ specification: Record<string, unknown>; revision: number; scope: string }>('/balance-stress/credit/example'),
  modeledStressExample: (schema:string) => j<{specification:Record<string,unknown>;revision:number}>(`/balance-stress/modeled/${encodeURIComponent(schema)}/example`),
  runModeledStress: (specification:Record<string,unknown>,expected_revision:number,large_book=false) => j<Job>('/balance-stress/modeled',{method:'POST',body:JSON.stringify({specification,expected_revision,large_book})}),
  creditPathStressExample: () => j<{ specification: Record<string, unknown>; revision: number; scope: string }>('/balance-stress/credit-path/example'),
  runCreditPathStress: (specification: Record<string, unknown>, expected_revision: number, large_book: boolean) =>
    j<Job>('/balance-stress/credit-path', {method:'POST',body:JSON.stringify({specification,expected_revision,large_book})}),
  runCreditStress: (specification: Record<string, unknown>, expected_revision: number, large_book: boolean) =>
    j<Job>('/balance-stress/credit', { method: 'POST', body: JSON.stringify({ specification, expected_revision, large_book }) }),
  stressManifest: (id: string) => j<StressManifest>(`/jobs/${encodeURIComponent(id)}/manifest`),
  resultPage: (id: string, path: string, offset: number, signal?: AbortSignal) =>
    j<ResultPage>(`/jobs/${encodeURIComponent(id)}/table?${new URLSearchParams({ path, offset: String(offset), limit: '100' })}`, { signal }),
  cancelJob: (id: string) => j<{ cancelled: boolean }>(`/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  downloadPartition: async (id: string, path: string, partition: number) => {
    const response = await fetch(`${BASE}/jobs/${encodeURIComponent(id)}/parquet?${new URLSearchParams({ path, partition: String(partition) })}`);
    if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
    return response.blob();
  },
  runBalanceStress: (specification: Record<string, unknown>, expected_revision: number) => j<Job>("/balance-stress/run", { method: "POST", body: JSON.stringify({ specification, expected_revision }) }),
  balanceStressInventory: () => j<{ revision: number; instruments: { source_id: string }[]; required_mapping: string[] }>('/balance-stress/inventory'),
  runSavedBalanceStress: (request: Record<string, unknown>, expected_revision: number) => j<Job>('/balance-stress/saved-book', { method: 'POST', body: JSON.stringify({ ...request, expected_revision }) }),
  settings: () => j<Settings>("/settings"),
  putSettings: (s: Settings) => j("/settings", { method: "PUT", body: JSON.stringify(s) }),
  assumptions: () => j<Row>("/assumptions"),
  putAssumptions: (p: Row) => j("/assumptions", { method: "PUT", body: JSON.stringify(p) }),
  scenarios: () => j<Record<string, Scenario>>("/scenarios"),
  putScenario: (s: Scenario) => j(`/scenarios/${s.name}`, { method: "PUT", body: JSON.stringify(s) }),
  rateShockPolicy: () => j<{ policy: RateShockPolicy; configured: boolean; metrics: string[]; revision: number; scenarios: Row[] }>("/rate-shocks/policy"),
  putRateShockPolicy: (policy: RateShockPolicy, expected_revision: number) =>
    j<{ ok: boolean; revision: number }>("/rate-shocks/policy", { method: "PUT", body: JSON.stringify({ policy, expected_revision }) }),
  capitalPolicy: () => j<{ configured: boolean; revision: number; policy: AociCet1Policy | null; capital: SuppliedCapital | null }>("/rate-shocks/capital-policy"),
  putCapitalPolicy: (body: { policy: AociCet1Policy | null; capital: SuppliedCapital | null }, expected_revision: number) =>
    j<{ ok: boolean; revision: number }>("/rate-shocks/capital-policy", { method: "PUT", body: JSON.stringify({ ...body, expected_revision }) }),
  runRateShocks: (expected_revision: number) => j<Job>("/rate-shocks/run", { method: "POST", body: JSON.stringify({ expected_revision }) }),
  pricingAssumptions: () => j<{ fields: Record<string, Record<string, [number, number]>>; defaults: Record<string, number> }>("/pricing/assumptions"),
  run: (kind: string, scenario?: string, books?: BookName[], pricing?: PricingOptions, priority?: "interactive" | "background") =>
    j<Job>("/run", { method: "POST", body: JSON.stringify({ kind, scenario, books, ...pricing, priority }) }),
  job: (id: string) => j<Job>(`/jobs/${id}`),
  jobResult: (id: string) => jArrow(`/jobs/${id}/result`),
  strategyEval: (alloc: unknown, signal?: AbortSignal) => jArrow("/strategy/eval", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(alloc), signal,
  }),
};

export interface CohortSummary {
  build_id:string;source_sha256:string;revision:number;tape_id:string;config:Record<string,unknown>;
  summary:{loans:number;cohorts:number;balance:number;compression:number;backend:string};warnings:string[];
  comparison?:{cohorts_before:number;cohorts_after:number;changed_members:number;balance_difference:number};
  refresh_summary?:{balance_before:number;balance_after:number;balance_change:number;counts:Record<string,number>;warning:string};
  pricing_support:Record<string,{supported:boolean;reason:string}>;
}

export interface DecisionAllocation { template: string; purchase_m: number; notional: number }
export interface DecisionReplay {
  'nii_total_$': number; nii_incremental: number[]; funding_gap: number[];
  kpis: { cet1_horizon_pct: number };
  kpi_path: { lcr_pct: number[]; nsfr_pct: number[]; 'd_eve_pct_eve_+200': number[] };
}
export interface DecisionEvaluation { version: number; revision: number; replay: DecisionReplay[] }
export interface DecisionResult extends DecisionEvaluation {
  session_id: string; feasible: boolean; validated: boolean; validation: string; message?: string;
  'worst_case_nii_$'?: number; allocation: DecisionAllocation[];
  binding_constraints: { constraint: string; shadow_price: number }[];
  changed_positions: string[]; changed_templates: string[]; scenarios: string[];
  units?: { template: string; h: number; side: number }[];
  horizon_months: number; initialization_ms: number;
  work: { positions_repriced: number; templates_rebuilt: number; total_positions: number; ffi_request_bytes: number };
  solver: { model_reused: boolean; simplex_iterations: number };
  timings_ms: { total: number; native_solve: number; pricing_and_coefficients: number; validation_and_publication: number };
}

export type RateShockLimit = { metric: "eve" | "nii_12m" | "nii_24m"; scenario: string; applicability: "internal_limit" | "not_applicable"; max_decline_pct: number | null };
export type RateShockPolicy = { schema: "rate-shock-1"; parallel_bp: number[]; ramp_bp: number[]; ramp_months: number; short_bp: number; long_bp: number;
  decay_years: number; steepener: [number, number]; flattener: [number, number]; floor: number | null; limits: RateShockLimit[] };
export type RateShockResult = { schema: string; status: string; counts: Record<string, number>; rows: Table; scenarios: Table; nii_monthly: Table;
  conventions: Record<string, string>; policy: RateShockPolicy; horizon_months: number; base_eve: number; base_hedge_value: number; revision: number;
  capital?: AociCet1Result };
export type SuppliedCapital = { cet1: number; rwa: number };
export type AociCet1Policy = { schema: "aoci-cet1-1"; identity: string; designation: { book: "mbs" | "loans"; id_prefix: string }[]; tax_rate: number;
  opt_out_elected: boolean; phase_in: { label: string; fraction: number }[]; opening_excluded_aoci: number;
  limit: { applicability: "internal_limit" | "not_applicable"; min_cet1_ratio_pct: number | null } | null };
export type AociCet1Result = { schema: string; identity: string; status: string; counts: Record<string, number>; rows: Table;
  afs: { positions: number; balance: number; fair_value: number }; capital: SuppliedCapital & { cet1_ratio_pct: number; source: string };
  conventions: Record<string, string> };

/** Metadata-only polling for reports whose tables are paged independently. */
export async function awaitJobStatus(id:string,ms=1500):Promise<Job>{
  for(;;){
    const status=await api.job(id);
    if(status.status==='error'||status.status==='done')return status;
    await new Promise(r=>setTimeout(r,ms));
  }
}

/** Poll a job to completion. Status/progress arrive as JSON; the computed
 *  result is fetched once (as an Arrow envelope) when the job is done and
 *  attached to `s.result`, preserving the consumer contract. */
export async function awaitJob(id: string, onTick?: (s: Job) => void, ms = 1500): Promise<Job> {
  for (;;) {
    const s = await api.job(id);
    onTick?.(s);
    if (s.status === "error") return s;
    if (s.status === "done") { s.result = await api.jobResult(id); return s; }
    await new Promise(r => setTimeout(r, ms));
  }
}

export const fmt$ = (v: number) =>
  Math.abs(v) >= 1e9 ? `$${(v / 1e9).toFixed(2)}B` :
  Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` :
  Math.abs(v) >= 1e3 ? `$${(v / 1e3).toFixed(0)}k` : `$${v.toFixed(0)}`;
export const fmtBp = (v: number) => `${v.toFixed(1)}bp`;

/** Readable text for a failed API call: the server's `detail` when it sent one. */
export function errorText(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error);
  const body = message.replace(/^\d+\s*/, "");
  try {
    const parsed = JSON.parse(body) as { detail?: unknown };
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch { /* not JSON: fall through */ }
  return body;
}

/* Rust workbench service (apps/api-rust), proxied same-origin at /native. Types are generated from
   the Rust contract (native-api.generated.ts); no Python service takes part in these calls. */
import type { Admission, AllocationEstimate, AllocationRequest, AllocationView, Composition, DocumentList, Job as NativeJob,
  JobSummary, LifecycleExample, LifecyclePlan, Manifest, ProducerReceipt, Requirement, RevisionHead, SavedBook, TablePage } from './native-api.generated';

/** A Rust service refusal; mapping refusals list each requirement and its fix. */
export class NativeError extends Error {
  constructor(public status: number, public code: string, detail: string, public requirements: Requirement[] = []) {
    super(`${code}: ${detail}`);
  }
}

async function native<T>(path: string, init?: RequestInit & { revision?: number; key?: string; ifMatch?: number }): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (init?.revision !== undefined) headers["X-Expected-Revision"] = String(init.revision);
  if (init?.ifMatch !== undefined) headers["If-Match"] = String(init.ifMatch);
  if (init?.key) headers["Idempotency-Key"] = init.key;
  const r = await fetch(path, { ...init, headers });
  const text = await r.text();
  const body = text ? JSON.parse(text) : null;
  if (!r.ok) throw new NativeError(r.status, body?.code ?? String(r.status), body?.detail ?? text, body?.requirements ?? []);
  return body as T;
}
const q = (params: Record<string, string | number | undefined>) =>
  new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)])).toString();

export const nativeApi = {
  head: () => native<RevisionHead>('/native/revisions/head'),
  example: () => native<LifecycleExample>('/native/lifecycle/example'),
  documents: (revision?: number) => native<DocumentList>(`/native/documents?${q({ revision })}`),
  book: (name: string, revision?: number) => native<SavedBook>(`/native/documents/${encodeURIComponent(name)}?${q({ revision })}`),
  plan: (name: string, revision?: number) => native<LifecyclePlan>(`/native/documents/${encodeURIComponent(name)}?${q({ revision })}`),
  save: (name: string, document: SavedBook | LifecyclePlan, ifMatch: number) =>
    native<RevisionHead>(`/native/documents/${encodeURIComponent(name)}`, { method: 'PUT', body: JSON.stringify(document), ifMatch }),
  compose: (book: string, plan: LifecyclePlan, revision: number) =>
    native<Composition>(`/native/lifecycle/compose?${q({ book })}`, { method: 'POST', body: JSON.stringify(plan), revision }),
  submit: (book: string, plan: LifecyclePlan, revision: number, key?: string) =>
    native<Admission>(`/native/lifecycle/runs?${q({ book })}`, { method: 'POST', body: JSON.stringify(plan), revision, key }),
  allocate: (book: string, body: AllocationRequest, revision: number, key?: string) =>
    native<Admission>(`/native/lifecycle/allocations?${q({ book })}`, { method: 'POST', body: JSON.stringify(body), revision, key }),
  allocation: (id: string) => native<AllocationView>(`/native/jobs/${encodeURIComponent(id)}/allocation`),
  /** Coefficient-only estimate: no pricing, never a validated plan. */
  evaluate: (id: string, selection: string[], minimum_usable_cash?: number) =>
    native<AllocationEstimate>(`/native/jobs/${encodeURIComponent(id)}/allocation/evaluate`, { method: 'POST', body: JSON.stringify({ selection, minimum_usable_cash }) }),
  jobs: (limit = 20) => native<JobSummary[]>(`/native/jobs?${q({ limit })}`),
  job: (id: string) => native<NativeJob>(`/native/jobs/${encodeURIComponent(id)}`),
  cancel: (id: string) => native<{ cancelled: boolean }>(`/native/jobs/${encodeURIComponent(id)}/cancel`, { method: 'POST' }),
  receipt: (id: string) => native<ProducerReceipt>(`/native/jobs/${encodeURIComponent(id)}/receipt`),
  manifest: (id: string) => native<Manifest>(`/native/jobs/${encodeURIComponent(id)}/manifest`),
  table: (id: string, table: string, offset = 0, limit = 100) =>
    native<TablePage>(`/native/jobs/${encodeURIComponent(id)}/tables/${encodeURIComponent(table)}?${q({ offset, limit })}`),
};

/** Waits for a native job to leave the queue (done, error or cancelled). */
export async function awaitNativeJob(id: string, onTick?: (j: NativeJob) => void, ms = 750): Promise<NativeJob> {
  for (;;) {
    const j = await nativeApi.job(id);
    onTick?.(j);
    if (j.status === 'native_done' || j.status === 'native_error' || j.status === 'native_cancelled') return j;
    await new Promise(r => setTimeout(r, ms));
  }
}
