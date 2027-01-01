import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { FileText, MessageSquarePlus, Upload } from "lucide-react";
import { analyticsApi } from "@/api/analytics";
import { documentsApi } from "@/api/documents";
import { tenantsApi } from "@/api/tenants";
import type { CreditStatusResponse } from "@/api/types";
import { useCreateSession } from "@/components/chat/useCreateSession";
import { Page } from "@/components/layout/Page";
import { Alert } from "@/components/ui/Alert";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Skeleton, SkeletonRows } from "@/components/ui/Skeleton";
import { UsageTable } from "@/components/UsageTable";
import { formatDuration, formatNumber, formatRelativeToNow } from "@/lib/format";

const RECENT = 5;

export function DashboardPage() {
  const createSession = useCreateSession();
  const summary = useQuery({ queryKey: ["analytics", "summary"], queryFn: analyticsApi.summary });
  const credits = useQuery({ queryKey: ["tenant", "credits"], queryFn: tenantsApi.credits });
  const tenant = useQuery({ queryKey: ["tenant", "me"], queryFn: tenantsApi.me, staleTime: Infinity });
  const documents = useQuery({ queryKey: ["documents"], queryFn: documentsApi.list });
  const logs = useQuery({ queryKey: ["analytics", "logs", RECENT], queryFn: () => analyticsApi.logs(RECENT) });

  const error = summary.error ?? credits.error ?? logs.error;
  const isNew = documents.data?.length === 0;

  return (
    <Page
      title="Dashboard"
      description={tenant.data?.name ?? "\u00a0"}
      actions={
        <>
          <ButtonLink to="/documents" variant="secondary">
            <Upload className="size-4" aria-hidden /> Add documents
          </ButtonLink>
          <Button onClick={() => createSession.mutate()} loading={createSession.isPending}>
            <MessageSquarePlus className="size-4" aria-hidden /> New chat
          </Button>
        </>
      }
    >
      {error && <Alert>{error.message}</Alert>}

      <div className="grid gap-4 lg:grid-cols-3">
        <CreditsPanel credits={credits.data} />
        <Card className="grid grid-cols-2 gap-px overflow-hidden bg-line lg:col-span-2">
          <Stat label="Requests" value={summary.data && formatNumber(summary.data.total_queries)} />
          <Stat label="Documents" value={documents.data && formatNumber(documents.data.length)} />
          <Stat label="Tokens used" value={summary.data && formatNumber(summary.data.total_tokens_consumed)} />
          <Stat label="Average time per request" value={summary.data && formatDuration(summary.data.avg_latency_ms)} />
        </Card>
      </div>

      <Card className="overflow-hidden">
        {isNew && !logs.data?.length ? (
          <EmptyState
            icon={FileText}
            title="Start with a document"
            description="Add a PDF, text or Markdown file, then ask questions about it. Each answer shows the passage it came from."
            action={<ButtonLink to="/documents">Add your first document</ButtonLink>}
          />
        ) : (
          <>
            <CardHeader>
              <CardTitle>Recent activity</CardTitle>
              <Link to="/analytics/logs" className="text-[0.8125rem] text-ink-soft transition-colors hover:text-ink">
                View all
              </Link>
            </CardHeader>
            {logs.data ? (
              logs.data.length > 0 ? (
                <UsageTable logs={logs.data} compact />
              ) : (
                <p className="px-5 py-10 text-center text-ink-soft">Questions, searches and processed documents appear here.</p>
              )
            ) : (
              !logs.error && <SkeletonRows rows={RECENT} />
            )}
          </>
        )}
      </Card>
    </Page>
  );
}

function CreditsPanel({ credits }: { credits: CreditStatusResponse | undefined }) {
  let note = "\u00a0";
  if (credits?.trial_ends_at) {
    const when = formatRelativeToNow(credits.trial_ends_at);
    note = `Trial ${when.endsWith("ago") ? "ended" : "ends"} ${when}`;
  } else if (credits?.next_refill_at) {
    note = `Refills ${formatRelativeToNow(credits.next_refill_at)}`;
  }
  return (
    <section className="flex min-h-44 flex-col justify-between rounded-xl bg-ink p-5 text-white">
      <div className="flex items-center justify-between">
        <h2 className="text-white/70">Credits left</h2>
        {credits && <span className="rounded-full border border-white/25 px-2.5 py-0.5 text-xs">{credits.plan_name}</span>}
      </div>
      <div>
        <p className="text-4xl font-semibold tracking-tight tabular-nums">
          {credits ? formatNumber(credits.credit_balance) : <span className="animate-breathe text-white/40">–</span>}
        </p>
        <p className="mt-1.5 text-white/70">{note}</p>
      </div>
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string | undefined }) {
  return (
    <div className="flex flex-col justify-between gap-3 bg-surface p-5">
      <p className="text-ink-soft">{label}</p>
      {value === undefined ? (
        <Skeleton className="h-7 w-20" />
      ) : (
        <p className="text-xl font-semibold tracking-tight text-ink tabular-nums">{value}</p>
      )}
    </div>
  );
}
