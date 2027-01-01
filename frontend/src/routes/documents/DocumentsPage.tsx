import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import { documentsApi } from "@/api/documents";
import { isInFlight, StatusBadge } from "@/components/documents/StatusBadge";
import { UploadDropzone } from "@/components/documents/UploadDropzone";
import { useRefreshUsage } from "@/components/documents/useRefreshUsage";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { FullPageSpinner } from "@/components/ui/Spinner";
import { useToast } from "@/components/ui/Toast";
import { formatBytes, formatDateTime } from "@/lib/format";

export function DocumentsPage() {
  const toast = useToast();
  const queryClient = useQueryClient();

  const { data: documents, isLoading, error } = useQuery({
    queryKey: ["documents"],
    queryFn: documentsApi.list,
    // Poll only while something is still being processed.
    refetchInterval: (query) => (query.state.data?.some((d) => isInFlight(d.status)) ? 3000 : false),
  });

  useRefreshUsage(documents?.filter((d) => isInFlight(d.status)).length ?? 0);

  const upload = useMutation({
    mutationFn: documentsApi.upload,
    onSuccess: (doc) => {
      if (doc.is_duplicate) toast.success(`"${doc.title}" was already uploaded - no new processing needed.`);
      else toast.success(`"${doc.title}" uploaded. Processing has started.`);
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
    onError: (err) => toast.error(err.message),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Documents</h1>
        <p className="text-sm text-slate-500">Upload files to make them searchable and available to chat.</p>
      </div>

      <UploadDropzone onFile={(f) => upload.mutate(f)} onReject={toast.error} uploading={upload.isPending} />

      {isLoading ? (
        <FullPageSpinner />
      ) : error ? (
        <Alert>{error.message}</Alert>
      ) : !documents || documents.length === 0 ? (
        <Card>
          <EmptyState
            icon={FileText}
            title="No documents yet"
            description="Upload your first PDF, text or Markdown file to get started."
          />
        </Card>
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-100 text-xs uppercase tracking-wide text-slate-400">
              <tr>
                <th className="px-5 py-3 font-medium">Name</th>
                <th className="px-5 py-3 font-medium">Size</th>
                <th className="px-5 py-3 font-medium">Status</th>
                <th className="px-5 py-3 font-medium">Uploaded</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {documents.map((doc) => (
                <tr key={doc.id}>
                  <td className="max-w-xs px-5 py-3">
                    <Link to={`/documents/${doc.id}`} className="block truncate font-medium text-brand-700 hover:underline">
                      {doc.title}
                    </Link>
                    {doc.status === "failed" && doc.error_message && (
                      <p className="mt-0.5 text-xs text-red-600">{doc.error_message}</p>
                    )}
                    {doc.warning && <p className="mt-0.5 text-xs text-amber-700">{doc.warning}</p>}
                  </td>
                  <td className="px-5 py-3 whitespace-nowrap text-slate-600">{formatBytes(doc.file_size_bytes)}</td>
                  <td className="px-5 py-3">
                    <StatusBadge status={doc.status} />
                  </td>
                  <td className="px-5 py-3 whitespace-nowrap text-slate-600">{formatDateTime(doc.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
