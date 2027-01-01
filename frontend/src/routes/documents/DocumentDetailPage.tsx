import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Trash2 } from "lucide-react";
import { documentsApi } from "@/api/documents";
import { ApiError } from "@/api/client";
import { isInFlight, StatusBadge } from "@/components/documents/StatusBadge";
import { useRefreshUsage } from "@/components/documents/useRefreshUsage";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader, CardTitle } from "@/components/ui/Card";
import { FullPageSpinner } from "@/components/ui/Spinner";
import { useToast } from "@/components/ui/Toast";
import { formatBytes, formatDateTime, formatLocation } from "@/lib/format";
import { useAuthStore } from "@/store/authStore";

export function DocumentDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const isAdmin = useAuthStore((s) => s.user?.role === "admin");

  const remove = useMutation({
    mutationFn: () => documentsApi.remove(id),
    onSuccess: () => {
      navigate("/documents", { replace: true });
      queryClient.removeQueries({ queryKey: ["documents", id] });
      void queryClient.invalidateQueries({ queryKey: ["documents"], exact: true });
    },
    onError: (err) => toast.error(err.message),
  });

  const { data: doc, isLoading, error } = useQuery({
    queryKey: ["documents", id],
    queryFn: () => documentsApi.detail(id),
    enabled: id !== "",
    retry: (count, err) => !(err instanceof ApiError && err.status === 404) && count < 1,
    refetchInterval: (query) => (query.state.data && isInFlight(query.state.data.status) ? 3000 : false),
  });

  useRefreshUsage(doc && isInFlight(doc.status) ? 1 : 0);

  const back = (
    <Link to="/documents" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800">
      <ArrowLeft className="size-4" aria-hidden /> All documents
    </Link>
  );

  if (isLoading) return <FullPageSpinner />;
  if (error || !doc) {
    return (
      <div className="space-y-4">
        {back}
        <Alert>{error instanceof ApiError && error.status === 404 ? "Document not found." : (error?.message ?? "Could not load document.")}</Alert>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {back}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="min-w-0 truncate text-xl font-semibold text-slate-900">{doc.title}</h1>
        <StatusBadge status={doc.status} />
        {isAdmin && (
          <Button
            variant="secondary"
            className="ml-auto"
            loading={remove.isPending}
            onClick={() => {
              if (window.confirm(`Delete "${doc.title}" for everyone in the workspace? This cannot be undone.`)) remove.mutate();
            }}
          >
            <Trash2 className="size-4" aria-hidden /> Delete
          </Button>
        )}
      </div>
      <p className="text-sm text-slate-500">
        {formatBytes(doc.file_size_bytes)} · uploaded {formatDateTime(doc.created_at)} · {doc.chunks.length} chunk
        {doc.chunks.length === 1 ? "" : "s"}
      </p>

      {doc.status === "failed" && <Alert>{doc.error_message ?? "Processing failed."}</Alert>}
      {doc.warning && <Alert tone="info">{doc.warning}</Alert>}
      {isInFlight(doc.status) && <Alert tone="info">This document is still being processed. This page updates automatically.</Alert>}

      {doc.chunks.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Extracted chunks</CardTitle>
          </CardHeader>
          <CardBody className="space-y-4">
            {doc.chunks.map((chunk) => (
              <div key={chunk.id} className="rounded-md border border-slate-100 bg-slate-50 p-3">
                <p className="mb-1 text-xs font-medium text-slate-400">
                  Chunk {chunk.chunk_index + 1}
                  {(chunk.page_number !== null || chunk.section !== null) && ` · ${formatLocation(chunk)}`}
                </p>
                <p className="text-sm whitespace-pre-wrap text-slate-700">{chunk.content}</p>
              </div>
            ))}
          </CardBody>
        </Card>
      )}
    </div>
  );
}
