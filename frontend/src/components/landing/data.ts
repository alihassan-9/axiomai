import {
  Calculator, Copy, FileSearch, GitCompare, History, Landmark, Percent, ScanSearch, ShieldAlert, Users,
  FingerprintPattern, Link2,
} from "lucide-react";

export type Tone = "bad" | "good" | "";

export interface Feature {
  icon: React.ElementType;
  caption: string;
  /** "list": a search box and result rows. "chat": a question and an answer. */
  kind: "list" | "chat";
  query: string;
  rows: [string, string, Tone?][];
}

export interface UseCase {
  name: string;
  short: string;
  icon: React.ElementType;
  title: string;
  body: string;
  outcome: string;
  features: Feature[];
}

export const USE_CASES: UseCase[] = [
  {
    name: "Overcharges",
    short: "Recompute every line, total and tax.",
    icon: Calculator,
    title: "Pricing: From Billed Amount to Agreed Amount",
    body: "Every line, total and tax is recomputed exactly. When a price doesn't match what you agreed, Axiom shows the line, the calculation and the amount to recover.",
    outcome: "Overcharges are recovered before payment, with the math attached.",
    features: [
      { icon: ScanSearch, caption: "Line-by-line recalculation of quantities, prices and totals", kind: "list",
        query: "Invoice 4471 · Globex Supplies",
        rows: [["Steel brackets · 8 × $35.63", "$285.00", "bad"], ["Agreed on PO-7781 · 8 × $30.00", "$240.00"], ["To recover", "$45.00", "good"]] },
      { icon: Percent, caption: "Tax rates and rounding checked against your tax codes", kind: "chat",
        query: "Why was the VAT flagged?",
        rows: [["VAT was charged at 20% on a zero-rated line. Corrected total is $1,180.00.", ""]] },
      { icon: History, caption: "Price history per supplier to spot quiet increases", kind: "list",
        query: "Globex · steel brackets",
        rows: [["March", "$30.00"], ["April", "$30.00"], ["May", "$35.63", "bad"]] },
    ],
  },
  {
    name: "Three-way match",
    short: "Purchase order, receipt and invoice must agree.",
    icon: GitCompare,
    title: "Three-Way Match: From Order to Approved Bill",
    body: "What you ordered, what arrived and what you were billed must agree before money moves. If a purchase order is missing, Axiom says so instead of calling the invoice clean.",
    outcome: "Only invoices backed by an order and a receipt reach payment.",
    features: [
      { icon: Link2, caption: "Automatic matching of invoices to purchase orders and goods receipts", kind: "list",
        query: "PO-7781",
        rows: [["Ordered · PO-7781", "8 units"], ["Received · GRN-1", "8 units"], ["Billed · INV-4471", "8 units", "good"]] },
      { icon: FileSearch, caption: "Missing or partial documents surfaced, never assumed", kind: "chat",
        query: "Is invoice 5120 ready to pay?",
        rows: [["Not yet. No purchase order matches this invoice, so it is held for a reviewer.", ""]] },
    ],
  },
  {
    name: "Fraud signals",
    short: "Insider fraud and duplicate payments held.",
    icon: ShieldAlert,
    title: "Fraud Signals: From Suspicion to Held Payment",
    body: "A supplier paid into a staff member's bank account. Bank details changed since the last invoice. The same invoice sent twice, or split to stay under a limit. Each is held for a person.",
    outcome: "Suspicious payments stop before money leaves the account.",
    features: [
      { icon: FingerprintPattern, caption: "Payee accounts compared against employee and vendor records", kind: "list",
        query: "Payee ****6702",
        rows: [["On record for employee", "E-104", "bad"], ["Globex Supplies", "bank changed", "bad"], ["Decision", "held"]] },
      { icon: Copy, caption: "Duplicates and split invoices caught across suppliers", kind: "chat",
        query: "Have we seen this invoice before?",
        rows: [["Yes. INV-4471 was paid on 12 May for the same amount. This copy is blocked.", ""]] },
    ],
  },
  {
    name: "Audit trail",
    short: "A tamper-evident trail your auditors can verify.",
    icon: Landmark,
    title: "Audit Trail: From Every Check to a Signed Record",
    body: "Every check, approval and change joins a tamper-evident chain your auditors can verify. Nobody approves their own work, and every decision names who made it.",
    outcome: "Audit-ready evidence for every invoice, without extra work.",
    features: [
      { icon: Users, caption: "Segregation of duties enforced on every approval", kind: "list",
        query: "Approvals · INV-4471",
        rows: [["Uploaded by", "A. Malik"], ["Reviewed by", "M. Chen", "good"], ["Self-approval", "blocked"]] },
      { icon: History, caption: "Hash-chained activity log, exportable for auditors", kind: "chat",
        query: "Can we prove nothing was edited?",
        rows: [["Yes. Every entry is hash-chained. The chain verifies with no gaps.", ""]] },
    ],
  },
];

export const FAQ: [string, string][] = [
  ["How do I know Axiom is right?",
    "Every finding shows its calculation and the line it came from. Pass or fail is decided by fixed rules, not by the AI, and Axiom lists the checks it could not run."],
  ["Does it replace our accountants or auditors?",
    "No. It does the first pass on every invoice so your team spends its time on the few that need judgement. People make every final decision, and Axiom is not an audit opinion."],
  ["Where does our invoice data go?",
    "Nowhere outside Axiom. The AI model runs on our own servers, invoices are never sent to an outside AI company, and you can export or delete everything at any time."],
  ["How do we get our vendors and purchase orders in?",
    "Export a CSV from QuickBooks, Xero, Tally, Odoo, Excel or similar and import it. Every row is checked first and nothing is imported until the whole file is right."],
];
