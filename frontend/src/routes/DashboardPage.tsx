import { useQuery } from "@tanstack/react-query";
import { Activity, Clock, Coins, Gauge, MessageSquare } from "lucide-react";
import { analyticsApi } from "@/api/analytics";
import { tenantsApi } from "@/api/tenants";
import { Card, CardBody, CardHeader, CardTitle } from "@/components/ui/Card";
import { StatCard } from "@/components/ui/StatCard";
import { FullPageSpinner } from "@/components/ui/Spinner";
import { formatNumber, formatRelativeToNow } from "@/lib/format";

export function DashboardPage() {
  const { data: summary, isLoading: loadingSummary } = useQuery({
    queryKey: ["analytics", "summary"],
    queryFn: analyticsApi.summary,
  });
  const { data: credits, isLoading: loadingCredits } = useQuery({
    queryKey: ["tenant", "credits"],
    queryFn: tenantsApi.credits,
  });

  if (loadingSummary || loadingCredits) return <FullPageSpinner />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Dashboard</h1>
        <p className="text-sm text-slate-500">An overview of your workspace&apos;s usage and plan.</p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Total queries" value={formatNumber(summary?.total_queries ?? 0)} icon={MessageSquare} />
        <StatCard
          label="Tokens consumed"
          value={formatNumber(summary?.total_tokens_consumed ?? 0)}
          icon={Activity}
        />
        <StatCard
          label="Credits charged"
          value={formatNumber(summary?.total_credits_charged ?? 0)}
          icon={Coins}
        />
        <StatCard
          label="Avg. latency"
          value={`${formatNumber(Math.round(summary?.avg_latency_ms ?? 0))} ms`}
          icon={Gauge}
        />
      </div>

      {credits && (
        <Card>
          <CardHeader>
            <CardTitle>Plan &amp; credits</CardTitle>
          </CardHeader>
          <CardBody className="flex flex-wrap items-center gap-8">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Plan</p>
              <p className="mt-0.5 text-sm font-semibold text-slate-900">{credits.plan_name}</p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Credit balance</p>
              <p className="mt-0.5 text-sm font-semibold text-slate-900">
                {formatNumber(credits.credit_balance)}
              </p>
            </div>
            {credits.trial_ends_at && (
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Trial ends</p>
                <p className="mt-0.5 flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                  <Clock className="size-3.5 text-slate-400" />
                  {formatRelativeToNow(credits.trial_ends_at)}
                </p>
              </div>
            )}
            {credits.next_refill_at && (
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Next refill</p>
                <p className="mt-0.5 flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                  <Clock className="size-3.5 text-slate-400" />
                  {formatRelativeToNow(credits.next_refill_at)}
                </p>
              </div>
            )}
          </CardBody>
        </Card>
      )}
    </div>
  );
}
