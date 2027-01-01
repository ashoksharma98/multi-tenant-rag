import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Trash2 } from "lucide-react";
import { documentsApi } from "@/api/documents";
import { ApiError } from "@/api/client";
import { isInFlight, StatusBadge } from "@/components/documents/StatusBadge";
import { useRefreshUsage } from "@/components/documents/useRefreshUsage";
import { Page } from "@/components/layout/Page";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, CardTitle } from "@/components/ui/Card";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { SkeletonRows } from "@/components/ui/Skeleton";
import { useToast } from "@/components/ui/Toast";
import { formatBytes, formatDateTime, formatLocation } from "@/lib/format";
import { useAuthStore } from "@/store/authStore";

export function DocumentDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const isAdmin = useAuthStore((s) => s.user?.role === "admin");

  const [confirming, setConfirming] = useState(false);

  const remove = useMutation({
    mutationFn: () => documentsApi.remove(id),
    onSuccess: () => {
      toast.success("Document deleted.");
      navigate("/documents", { replace: true });
      queryClient.removeQueries({ queryKey: ["documents", id] });
      void queryClient.invalidateQueries({ queryKey: ["documents"], exact: true });
    },
    onError: (err) => {
      setConfirming(false);
      toast.error(err.message);
    },
  });

  const { data: doc, error } = useQuery({
    queryKey: ["documents", id],
    queryFn: () => documentsApi.detail(id),
    enabled: id !== "",
    retry: (count, err) => !(err instanceof ApiError && err.status === 404) && count < 1,
    refetchInterval: (query) => (query.state.data && isInFlight(query.state.data.status) ? 3000 : false),
  });

  useRefreshUsage(doc && isInFlight(doc.status) ? 1 : 0);

  const back = (
    <Link to="/documents" className="inline-flex items-center gap-1.5 text-ink-soft transition-colors hover:text-ink">
      <ArrowLeft className="size-4" aria-hidden /> Documents
    </Link>
  );

  if (!doc) {
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <Page title={notFound ? "Document not found" : "Document"} before={back}>
        {error ? (
          <Alert>{notFound ? "It may have been deleted by an admin." : error.message}</Alert>
        ) : (
          <Card>
            <SkeletonRows />
          </Card>
        )}
      </Page>
    );
  }

  return (
    <Page
      title={doc.title}
      before={back}
      description={
        <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <StatusBadge status={doc.status} />
          <span>{formatBytes(doc.file_size_bytes)}</span>
          <span>Added {formatDateTime(doc.created_at)}</span>
        </span>
      }
      actions={
        isAdmin && (
          <Button variant="secondary" onClick={() => setConfirming(true)}>
            <Trash2 className="size-4" aria-hidden /> Delete
          </Button>
        )
      }
    >
      {doc.status === "failed" && <Alert>{doc.error_message ?? "This document could not be processed."}</Alert>}
      {doc.warning && <Alert tone="warning">{doc.warning}</Alert>}
      {isInFlight(doc.status) && <Alert tone="info">This document is being processed. The page updates by itself.</Alert>}

      {doc.chunks.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Text used for answers</CardTitle>
            <span className="text-[0.8125rem] text-ink-faint">
              {doc.chunks.length} passage{doc.chunks.length === 1 ? "" : "s"}
            </span>
          </CardHeader>
          <ol className="divide-y divide-line">
            {doc.chunks.map((chunk) => (
              <li key={chunk.id} className="gap-6 px-5 py-4 sm:flex">
                <p className="mb-1 shrink-0 text-[0.8125rem] text-ink-faint sm:w-36">
                  <span className="font-medium text-ink tabular-nums">{chunk.chunk_index + 1}</span>
                  {(chunk.page_number !== null || chunk.section !== null) && (
                    <span className="ml-2 break-words sm:mt-0.5 sm:ml-0 sm:block">{formatLocation(chunk)}</span>
                  )}
                </p>
                <p className="max-w-prose min-w-0 leading-relaxed break-words whitespace-pre-wrap text-ink-soft">{chunk.content}</p>
              </li>
            ))}
          </ol>
        </Card>
      )}

      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Delete this document?"
        description={`"${doc.title}" will be removed for everyone in the workspace, and answers can no longer use it. This can't be undone.`}
        confirmLabel="Delete document"
        loading={remove.isPending}
        onConfirm={() => remove.mutate()}
      />
    </Page>
  );
}
