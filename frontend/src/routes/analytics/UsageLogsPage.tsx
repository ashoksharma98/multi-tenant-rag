import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Activity } from "lucide-react";
import { analyticsApi } from "@/api/analytics";
import { Page } from "@/components/layout/Page";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { NumberSelect } from "@/components/ui/Select";
import { SkeletonRows } from "@/components/ui/Skeleton";
import { UsageTable } from "@/components/UsageTable";
import { useAuthStore } from "@/store/authStore";

export function UsageLogsPage() {
  const [limit, setLimit] = useState(50);
  const isAdmin = useAuthStore((s) => s.user?.role === "admin");

  const { data: logs, error } = useQuery({
    queryKey: ["analytics", "logs", limit],
    queryFn: () => analyticsApi.logs(limit),
    placeholderData: keepPreviousData,
  });

  return (
    <Page
      title="Usage logs"
      description={`${isAdmin ? "Every AI request in your workspace" : "Your AI requests"}, newest first.`}
      actions={
        <div className="-mx-2.5">
          <NumberSelect label="Show" value={limit} options={[25, 50, 100, 200]} onChange={setLimit} />
        </div>
      }
    >
      {error ? (
        <Alert>{error.message}</Alert>
      ) : (
        <Card className="overflow-hidden">
          {!logs ? (
            <SkeletonRows rows={8} />
          ) : logs.length === 0 ? (
            <EmptyState icon={Activity} title="No usage yet" description="Questions, searches and processed documents appear here." />
          ) : (
            <UsageTable logs={logs} />
          )}
        </Card>
      )}
    </Page>
  );
}
