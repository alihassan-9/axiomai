"use client";

// The Admin page's plan card: shows the current plan and, when online payments are
// configured on the server, opens Paddle's checkout to upgrade. Paddle takes the card
// and tells our backend (webhook); the plan changes there, never from the browser.
import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CreditCard, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import type { Usage } from "@/lib/types";
import { PRICING, SALES_EMAIL } from "@/lib/pricing";
import { useAuth } from "@/stores/auth";
import { formatDate } from "@/lib/utils";
import { Button, Card, CardHeader, ErrorNote } from "@/components/ui";

interface BillingConfig { enabled: boolean; environment: string; client_token: string; prices: Record<string, string> }
interface PaddleJs {
  Environment: { set: (env: string) => void };
  Initialize: (opts: { token: string; eventCallback?: (e: { name?: string }) => void }) => void;
  Checkout: { open: (opts: Record<string, unknown>) => void };
}
declare global { interface Window { Paddle?: PaddleJs } }

let paddleReady: Promise<PaddleJs> | null = null;

function loadPaddle(cfg: BillingConfig, onCompleted: () => void): Promise<PaddleJs> {
  paddleReady ??= new Promise<PaddleJs>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://cdn.paddle.com/paddle/v2/paddle.js";
    script.async = true;
    script.onload = () => {
      const paddle = window.Paddle;
      if (!paddle) { reject(new Error("Paddle did not load")); return; }
      if (cfg.environment === "sandbox") paddle.Environment.set("sandbox");
      paddle.Initialize({
        token: cfg.client_token,
        eventCallback: (e) => { if (e.name === "checkout.completed") onCompleted(); },
      });
      resolve(paddle);
    };
    script.onerror = () => { paddleReady = null; reject(new Error("Couldn't reach the payment page. Check your connection.")); };
    document.head.appendChild(script);
  });
  return paddleReady;
}

const STATUS_NOTE: Record<string, string> = {
  active: "Paid by card through Paddle",
  trialing: "Paid plan, in its trial period",
  past_due: "Last payment failed. Paddle is retrying; update your card from the payment email",
  canceled: "Subscription cancelled",
  paused: "Subscription paused",
};

export function BillingCard({ usage }: { usage?: Usage }) {
  const queryClient = useQueryClient();
  const user = useAuth((s) => s.user);
  const [error, setError] = useState<string | null>(null);
  const [opening, setOpening] = useState<string | null>(null);
  const config = useQuery({
    queryKey: ["billing-config"],
    queryFn: async () => (await api.get<BillingConfig>("/billing/config")).data,
    staleTime: Infinity,
  });

  const current = usage?.plan_tier ?? "";
  const paidPlans = PRICING.filter((p) => p.id === "starter" || p.id === "professional");
  const subscribed = ["active", "trialing", "past_due"].includes(usage?.billing_status ?? "");

  async function upgrade(planId: string) {
    const cfg = config.data;
    const priceId = cfg?.prices[planId];
    if (!cfg?.enabled || !priceId || !user) return;
    setError(null);
    setOpening(planId);
    try {
      const paddle = await loadPaddle(cfg, () => {
        // The webhook may land a moment after the checkout closes.
        for (const delay of [1500, 5000, 12000]) {
          setTimeout(() => void queryClient.invalidateQueries({ queryKey: ["admin-usage"] }), delay);
        }
      });
      paddle.Checkout.open({
        items: [{ priceId, quantity: 1 }],
        customer: { email: user.email },
        customData: { org_id: user.org_id, user_id: user.id },
        settings: { displayMode: "overlay", theme: "light" },
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't open the payment page.");
    } finally {
      setOpening(null);
    }
  }

  const contact = SALES_EMAIL ? `mailto:${SALES_EMAIL}?subject=Axiom%20plan` : null;

  return (
    <Card className="mt-6">
      <CardHeader icon={CreditCard} title="Plan and billing"
        subtitle={usage?.billing_status ? STATUS_NOTE[usage.billing_status] ?? usage.billing_status
          : usage?.trial_ends_at ? `Trial ends ${formatDate(usage.trial_ends_at)}. Choose a plan to keep paid features.`
            : "Compare plans on the pricing page"}
        action={<Link href="/pricing" className="text-sm font-medium text-brand-700 hover:underline">See all plans</Link>} />
      <div className="grid gap-4 p-5 md:grid-cols-2">
        {paidPlans.map((plan) => {
          const isCurrent = current === plan.id;
          return (
            <div key={plan.id} className="flex flex-col justify-between gap-4 rounded-xl border border-brand-100 p-4">
              <div>
                <div className="flex items-baseline justify-between gap-3">
                  <span className="font-semibold text-brand-900">{plan.name}</span>
                  <span className="text-sm text-brand-600"><b className="text-brand-900">{plan.price}</b> {plan.period}</span>
                </div>
                <div className="mt-1 text-xs text-brand-500">{plan.invoices} · {plan.users}</div>
              </div>
              {isCurrent ? (
                <span className="self-start rounded-full bg-accent-50 px-3 py-1 text-xs font-semibold text-accent-700">Current plan</span>
              ) : config.data?.enabled && !subscribed ? (
                <Button className="self-start" disabled={!!opening} onClick={() => void upgrade(plan.id)}>
                  <Sparkles className="h-4 w-4" /> {opening === plan.id ? "Opening…" : `Upgrade to ${plan.name}`}
                </Button>
              ) : subscribed ? (
                <span className="text-xs text-brand-500">
                  To change plan, {contact ? <a href={contact} className="font-medium text-brand-700 hover:underline">contact us</a> : "contact support"}.
                </span>
              ) : (
                <span className="text-xs text-brand-500">
                  {contact ? <a href={contact} className="font-medium text-brand-700 hover:underline">Contact us</a> : "Contact support"} to
                  upgrade by invoice.
                </span>
              )}
            </div>
          );
        })}
      </div>
      {error && <div className="px-5 pb-5"><ErrorNote message={error} /></div>}
    </Card>
  );
}
