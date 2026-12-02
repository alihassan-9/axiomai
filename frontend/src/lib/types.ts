// API contract types: mirror backend/app/schemas.

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  password_change_required?: boolean;
  /** Two-factor sign-in: tokens are empty; exchange mfa_token and a code at /auth/2fa/verify. */
  mfa_required?: boolean;
  mfa_token?: string;
}

export interface User {
  id: string;
  org_id: string;
  email: string;
  full_name: string;
  role: "admin" | "analyst" | "viewer";
  is_active: boolean;
  must_change_password?: boolean;
  totp_enabled?: boolean;
  /** Returned only when the request changed the password (other sessions were ended). */
  tokens?: TokenPair | null;
  created_at: string;
}

export interface Doc {
  id: string;
  type: "invoice" | "policy";
  filename: string;
  content_type: string;
  size_bytes: number;
  status: string;
  error?: string | null;
  created_at: string;
  recovery_status?: "" | "claimed" | "recovered" | "written_off";
  recovered_amount?: number;
  recovery_note?: string;
  recovery_updated_at?: string | null;
}

export interface LineItem {
  description: string;
  category: string;
  quantity: number | null;
  unit_price: number | null;
  line_total: number | null;
  confidence?: number;
  amount_only?: boolean; // one charge per row, no quantity or unit price on the document
}

export interface Invoice {
  vendor: string;
  invoice_number: string;
  invoice_date: string;
  currency: string;
  line_items: LineItem[];
  subtotal: number | null;
  tax_rate: number | null;
  tax_amount: number | null;
  grand_total: number | null;
  discount_amount?: number | null;
  discount_label?: string;       // e.g. "Agency commission"; a discount otherwise
  previous_balance?: number;     // earlier unpaid balance printed on a statement-style invoice
  amount_due?: number;           // this invoice's total plus the previous balance
}

export interface MathFinding {
  check: string;
  code?: string; // stable finding code, see backend/app/finance/codes.py
  kind?: "discrepancy" | "unverifiable";
  expected?: number;
  actual?: number;
  delta?: number;
  citation: string;
  severity: string;
  formula: string;
}

export interface PolicyFinding {
  source: string;
  severity: string;
  message: string;
  location?: string;
  policy_name?: string;
  policy_quote?: string;
  actual?: unknown;
  threshold?: unknown;
}

export interface Violation {
  id: string;
  rule_id: string | null;
  category: string;
  severity: string;
  explanation: string;
  detail_json: Record<string, unknown>;
}

export interface Audit {
  id: string;
  doc_id: string;
  status: "pending" | "running" | "completed" | "failed";
  findings_json: {
    invoice?: Invoice;
    math_findings?: MathFinding[];
    policy_findings?: PolicyFinding[];
    math_passed?: boolean;
    verification_status?: "verified" | "incomplete" | "discrepancies_found";
    corrected?: boolean;
    proposed_correction?: {
      invoice: Invoice;
      math_findings: MathFinding[];
      savings_amount: number;
      verification_status: string;
      grounding_confidence: number;
    } | null;
    review_required?: boolean;
    review_reasons?: string[];
    llm_summary?: string;
    llm_summary_status?: "accepted" | "rejected_unverified_numbers" | "unavailable" | "pending";
    math_status?: "verified" | "incomplete" | "discrepancies_found";
    control_findings?: ControlFinding[];
    scope?: ScopeItem[];
    risk?: RiskAssessment;
    matched_vendor?: string;
    po_overcharge?: number;
    normalized?: { invoice_date?: string; due_date?: string };
    review?: { decision: string; notes: string; reviewer_email: string; decided_at: string; self_review: boolean };
    investigation_findings?: ControlFinding[];
    investigation?: { vendor: string; trusted_invoices: number; checked: string[]; notes: string[] } | null;
    orchestration?: {
      engine: string;
      fallback_reason?: string;
      steps: { step: string; duration_ms: number }[];
      decisions?: { step: number; agent: string; reason: string; handles: number[] }[];
      messages?: { id: number; sender: string; to: string; topic: string; reason: string; status: string }[];
    };
    extraction_method?: string;
    extraction_confidence?: number;
  };
  narrative: string;
  savings_amount: number;
  error?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
  violations?: Violation[];
}

export interface PolicyRule {
  field: string;
  operator: "lt" | "lte" | "gt" | "gte" | "eq" | "neq" | "in" | "not_in" | "contains";
  value: unknown;
  when?: Record<string, unknown> | null;
  severity: "info" | "low" | "medium" | "high" | "critical";
  message: string;
}

export interface Policy {
  id: string;
  name: string;
  description: string;
  rule_json: { rules: PolicyRule[] };
  source_doc_id: string | null;
  is_active: boolean;
  created_at: string;
}

export interface Summary {
  total_audits: number;
  completed_audits: number;
  failed_audits: number;
  total_violations: number;
  compliance_score: number;
  total_savings: number;
  documents_processed: number;
  claimed_amount: number;
  claimed_invoices: number;
  recovered_amount: number;
  recovered_invoices: number;
  written_off_amount: number;
  open_amount: number;
  plan_tier: string;
}

export interface TrendPoint {
  date: string;
  audits: number;
  violations: number;
  savings: number;
}

export interface ProgressEvent {
  step: string;
  status: string;
  message?: string;
  progress: number;
}

export interface AuditLogEntry {
  id: string;
  user_id: string | null;
  action: string;
  entity: string;
  entity_id: string;
  ip_address: string;
  detail: Record<string, unknown>;
  timestamp: string;
  seq: number | null;
  prev_hash: string;
  entry_hash: string;
}

export interface AuditChainStatus {
  valid: boolean;
  entries_checked: number;
  legacy_unchained: number;
  head_seq: number;
  first_break: { seq: number; entry_id: string | null; reason: string } | null;
}

export interface Usage {
  documents_uploaded: number;
  audits_run: number;
  storage_bytes: number;
  plan_tier: string;
  plan_name: string;
  trial_ends_at: string | null;
  invoices_this_month: number;
  invoice_limit: number | null;
  seats_used: number;
  seat_limit: number | null;
  require_2fa: boolean;
  billing_status: string; // Paddle subscription status, "" when billed manually
}

// finance controls

export interface ScopeItem {
  area: string;
  status: "performed" | "partial" | "not_performed";
  detail: string;
}

export interface ControlFinding {
  code: string;
  category: string;
  kind: "discrepancy" | "unverifiable" | "signal";
  severity: string;
  check: string;
  citation: string;
  material?: boolean;
  amount_at_risk?: number;
  amount_at_risk_base?: number;
}

export interface RiskAssessment {
  score: number;
  level: "low" | "medium" | "high";
  breakdown: { code: string; points: number }[];
  materiality: number;
  fx_rate: number | null;
  largest_exposure_base: number;
}

export interface Review {
  id: string;
  audit_id: string;
  status: "pending" | "decided" | "superseded";
  reasons: string[];
  risk_score: number;
  decision: "" | "confirm" | "accept_correction" | "override";
  notes: string;
  reviewer_id: string | null;
  created_at: string;
  decided_at: string | null;
  vendor: string;
  invoice_number: string;
  grand_total: number | null;
  currency: string;
}

export interface AuditSettingsData {
  jurisdiction: string;
  base_currency: string;
  date_order: "DMY" | "MDY";
  materiality_amount: number;
  approval_threshold: number | null;
  po_required_above: number | null;
  price_tolerance_pct: number;
  duplicate_window_days: number;
  review_risk_score: number;
}

export interface VendorRecord {
  id: string;
  name: string;
  tax_id: string;
  bank_account: string;
  country: string;
  currency: string;
  status: "approved" | "pending" | "blocked";
}

/** Staff register entry: identifiers come back masked (e.g. "****6702"), never in full. */
export interface EmployeeRecord {
  id: string;
  name: string;
  employee_code: string;
  tax_id_masked: string;
  bank_account_masked: string;
  active: boolean;
}

export interface PurchaseOrderRecord {
  id: string;
  po_number: string;
  vendor_name: string;
  currency: string;
  order_date: string;
  status: string;
  lines: { description: string; quantity: number; unit_price: number }[];
}

export interface ReceiptRecord {
  id: string;
  po_number: string;
  receipt_number: string;
  received_date: string;
  lines: { description: string; quantity: number }[];
}

export interface TaxRuleRecord {
  id: string;
  jurisdiction: string;
  category: string;
  rate: number;
  treatment: "standard" | "exempt" | "zero_rated" | "reverse_charge";
  name: string;
  effective_from: string;
  effective_to: string;
}

export interface FxRateRecord {
  id: string;
  currency: string;
  rate: number;
  rate_date: string;
}

export interface AccountRecord {
  id: string;
  code: string;
  name: string;
  type: "asset" | "liability" | "equity" | "revenue" | "expense";
  is_active: boolean;
}

export interface JournalCheckResult {
  valid: boolean;
  debit_total: number;
  credit_total: number;
  findings: { code: string; severity: string; message: string }[];
}

export interface ReconciliationResult {
  matched: { rule: string; bank_index: number; ledger_index: number; amount: number; difference: number;
             date_gap_days: number | null }[];
  unmatched_bank: { index: number; amount: number; date: string; reference: string; description: string }[];
  unmatched_ledger: { index: number; amount: number; date: string; reference: string; description: string }[];
  possible_duplicate_bank_lines: { index: number; duplicate_of: number; amount: number }[];
  invalid_rows: { side: string; index: number; problem: string }[];
  bank_total: number;
  ledger_total: number;
  difference: number;
  reconciled: boolean;
}

// email intake

export interface InboundEmail {
  id: string;
  sender: string;
  subject: string;
  status: "processed" | "no_invoices";
  accepted: number;
  rejected: { name: string; reason: string }[];
  audit_ids: string[];
  created_at: string;
}

export interface EmailIntake {
  enabled: boolean;
  address: string;
  recent: InboundEmail[];
}
