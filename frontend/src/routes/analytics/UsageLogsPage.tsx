import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ListChecks } from "lucide-react";
import { analyticsApi } from "@/api/analytics";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Select } from "@/components/ui/Input";
import { FullPageSpinner } from "@/components/ui/Spinner";
import { formatDateTime, formatNumber } from "@/lib/format";
import { useAuthStore } from "@/store/authStore";

export function UsageLogsPage() {
  const [limit, setLimit] = useState(50);
  const isAdmin = useAuthStore((s) => s.user?.role === "admin");

  const { data: logs, isLoading, error } = useQuery({
    queryKey: ["analytics", "logs", limit],
    queryFn: () => analyticsApi.logs(limit),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Usage logs</h1>
          <p className="text-sm text-slate-500">
            {isAdmin ? "Every AI request in your workspace." : "Your AI requests."} Most recent first.
          </p>
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          Show
          <Select value={limit} onChange={(e) => setLimit(Number(e.target.value))} className="w-24">
            {[25, 50, 100, 200].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </Select>
        </label>
      </div>

      {isLoading ? (
        <FullPageSpinner />
      ) : error ? (
        <Alert>{error.message}</Alert>
      ) : !logs || logs.length === 0 ? (
        <Card>
          <EmptyState icon={ListChecks} title="No usage yet" description="Searches, chats and uploads will be logged here." />
        </Card>
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-100 text-xs uppercase tracking-wide text-slate-400">
              <tr>
                <th className="px-4 py-3 font-medium">When</th>
                <th className="px-4 py-3 font-medium">Endpoint</th>
                <th className="px-4 py-3 font-medium">Query</th>
                <th className="px-4 py-3 text-right font-medium">Tokens</th>
                <th className="px-4 py-3 text-right font-medium">Credits</th>
                <th className="px-4 py-3 text-right font-medium">Latency</th>
                <th className="px-4 py-3 text-right font-medium">Chunks</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((log) => (
                <tr key={log.id}>
                  <td className="px-4 py-3 whitespace-nowrap text-slate-600">{formatDateTime(log.created_at)}</td>
                  <td className="px-4 py-3 font-mono text-xs whitespace-nowrap text-slate-700">{log.endpoint}</td>
                  <td className="max-w-xs px-4 py-3">
                    <span className="block truncate text-slate-700" title={log.query_text}>
                      {log.query_text}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right text-slate-600">{formatNumber(log.total_tokens)}</td>
                  <td className="px-4 py-3 text-right text-slate-600">{formatNumber(log.credits_charged)}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap text-slate-600">
                    {formatNumber(Math.round(log.latency_ms))} ms
                  </td>
                  <td className="px-4 py-3 text-right text-slate-600">{log.chunks_retrieved}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
