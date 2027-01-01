import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import { documentsApi } from "@/api/documents";
import { isInFlight, StatusBadge } from "@/components/documents/StatusBadge";
import { UploadDropzone } from "@/components/documents/UploadDropzone";
import { useRefreshUsage } from "@/components/documents/useRefreshUsage";
import { Page } from "@/components/layout/Page";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { SkeletonRows } from "@/components/ui/Skeleton";
import { Table, TableBody, TableHead, Td, Th } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { formatBytes, formatDateTime } from "@/lib/format";

export function DocumentsPage() {
  const toast = useToast();
  const queryClient = useQueryClient();

  const { data: documents, error } = useQuery({
    queryKey: ["documents"],
    queryFn: documentsApi.list,
    // Poll only while something is still being processed.
    refetchInterval: (query) => (query.state.data?.some((d) => isInFlight(d.status)) ? 3000 : false),
  });

  useRefreshUsage(documents?.filter((d) => isInFlight(d.status)).length ?? 0);

  const upload = useMutation({
    mutationFn: documentsApi.upload,
    onSuccess: (doc) => {
      if (doc.is_duplicate) toast.success(`"${doc.title}" is already in your documents.`);
      else toast.success(`"${doc.title}" was added and is being processed.`);
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
    onError: (err) => toast.error(err.message),
  });

  return (
    <Page title="Documents" description="The files your workspace can search and ask questions about.">
      <UploadDropzone onFile={(f) => upload.mutate(f)} onReject={toast.error} uploading={upload.isPending} />

      {error ? (
        <Alert>{error.message}</Alert>
      ) : (
        <Card className="overflow-hidden">
          {!documents ? (
            <SkeletonRows />
          ) : documents.length === 0 ? (
            <EmptyState
              icon={FileText}
              title="No documents yet"
              description="Add a file above. It's ready for questions as soon as it has been processed."
            />
          ) : (
            <Table>
              <TableHead>
                <tr>
                  <Th>Name</Th>
                  <Th>Status</Th>
                  <Th className="hidden text-right sm:table-cell">Size</Th>
                  <Th className="hidden text-right md:table-cell">Added</Th>
                </tr>
              </TableHead>
              <TableBody>
                {documents.map((doc) => (
                  <tr key={doc.id} className="relative transition-colors hover:bg-canvas">
                    <Td className="w-full max-w-0 min-w-40">
                      {/* The link covers the whole row. */}
                      <Link
                        to={`/documents/${doc.id}`}
                        title={doc.title}
                        className="block truncate font-medium text-ink after:absolute after:inset-0"
                      >
                        {doc.title}
                      </Link>
                      {doc.status === "failed" && doc.error_message && (
                        <p className="mt-0.5 text-[0.8125rem] text-critical">{doc.error_message}</p>
                      )}
                      {doc.warning && <p className="mt-0.5 text-[0.8125rem] text-caution">{doc.warning}</p>}
                    </Td>
                    <Td>
                      <StatusBadge status={doc.status} />
                    </Td>
                    <Td className="hidden text-right whitespace-nowrap tabular-nums sm:table-cell">
                      {formatBytes(doc.file_size_bytes)}
                    </Td>
                    <Td className="hidden text-right whitespace-nowrap md:table-cell">{formatDateTime(doc.created_at)}</Td>
                  </tr>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      )}
    </Page>
  );
}
