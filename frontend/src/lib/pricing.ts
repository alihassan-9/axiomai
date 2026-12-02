/**
 * What the pricing page shows. The limits must match backend/app/core/plans.py, and
 * each paid price must match the price you create in Paddle (Paddle charges what is
 * set there; this file only displays it). Change both together.
 *
 * Every plan includes every check; plans differ only in volume, users and support,
 * because the backend enforces only those limits. Don't list a feature as paid-only
 * unless the backend actually restricts it.
 */
export interface PricingPlan {
  id: "free" | "starter" | "professional" | "enterprise";
  name: string;
  price: string; // shown as-is
  period: string;
  blurb: string;
  invoices: string;
  users: string;
  features: string[];
  highlight?: boolean;
}

export const TRIAL_DAYS = 14;

export const PRICING: PricingPlan[] = [
  {
    id: "free", name: "Free", price: "$0", period: "forever",
    blurb: "For trying Axiom on a handful of invoices.",
    invoices: "50 invoices / month", users: "2 users",
    features: ["Every check Axiom runs", "Review queue and audit reports", "Email support"],
  },
  {
    id: "starter", name: "Starter", price: "$149", period: "per month",
    blurb: "For a small finance team checking every supplier invoice.",
    invoices: "500 invoices / month", users: "5 users",
    features: ["Every check Axiom runs", "Invoices by email", "Email support, reply within one business day"],
  },
  {
    id: "professional", name: "Professional", price: "$449", period: "per month", highlight: true,
    blurb: "For finance departments with steady monthly volume.",
    invoices: "3,000 invoices / month", users: "25 users",
    features: ["Every check Axiom runs", "Onboarding session for your team", "Priority support, same business day"],
  },
  {
    id: "enterprise", name: "Enterprise", price: "Custom", period: "annual agreement",
    blurb: "For groups with high volumes or their own hosting needs.",
    invoices: "Unlimited invoices", users: "Unlimited users",
    features: ["Every check Axiom runs", "Dedicated or on-premises deployment", "Data residency of your choice",
      "Signed Data Processing Agreement and uptime commitment"],
  },
];

/** Where "Contact us" goes. Set NEXT_PUBLIC_SALES_EMAIL before launch. */
export const SALES_EMAIL = process.env.NEXT_PUBLIC_SALES_EMAIL || "";
