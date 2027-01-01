import { useQuery } from "@tanstack/react-query";
import { documentsApi } from "@/api/documents";

/** Document names by id, for results that only carry the id. Shares its cache with the Documents page. */
export function useDocumentTitles(): Map<string, string> {
  const { data } = useQuery({ queryKey: ["documents"], queryFn: documentsApi.list });
  return new Map(data?.map((d) => [d.id, d.title]));
}
