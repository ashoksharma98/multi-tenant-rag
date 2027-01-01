import { Link } from "react-router-dom";
import { FileText } from "lucide-react";
import type { CitationCheck, SearchResultChunk } from "@/api/types";
import { useDocumentTitles } from "@/components/documents/useDocumentTitles";
import { sourceElementId } from "@/lib/answer";
import { formatLocation } from "@/lib/format";

interface SourceListProps {
  id: string;
  sources: SearchResultChunk[];
  check: CitationCheck | null;
}

/** Retrieved chunks for an answer. Cited ones open with the quote that supports the claim. */
export function SourceList({ id, sources, check }: SourceListProps) {
  const titles = useDocumentTitles();
  if (sources.length === 0) return null;
  const quotes = new Map(check?.citations.map((c) => [c.number, c.quote]));
  const invalid = check?.invalid_citations ?? [];
  return (
    <>
      {invalid.length > 0 && (
        <p className="mt-2 text-xs text-amber-700" role="status">
          The model also cited {invalid.length === 1 ? "source" : "sources"} {invalid.join(", ")}, which {invalid.length === 1 ? "does" : "do"} not
          exist. Treat that part of the answer with caution.
        </p>
      )}
      <details className="mt-2 rounded-md border border-slate-200 bg-white text-sm">
        <summary className="cursor-pointer px-3 py-2 font-medium text-slate-600 select-none">
          {sources.length} source{sources.length === 1 ? "" : "s"}
          {quotes.size > 0 && `, ${quotes.size} cited`}
        </summary>
        <ol className="space-y-2 border-t border-slate-100 p-3">
          {sources.map((s, i) => {
            const quote = quotes.get(i + 1);
            return (
              <li
                key={s.chunk_id}
                id={sourceElementId(id, i + 1)}
                tabIndex={-1}
                className="space-y-1 rounded p-1 focus:bg-brand-50 focus:outline-none"
              >
                <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                  <FileText className="size-3.5" aria-hidden />
                  <span className="font-semibold text-slate-700">{i + 1}</span>
                  <Link to={`/documents/${s.document_id}`} className="text-brand-700 hover:underline">
                    {titles.get(s.document_id) ?? "View document"}
                  </Link>
                  <span>· {formatLocation(s)}</span>
                  {quote !== undefined && <span className="font-medium text-brand-700">· cited</span>}
                </div>
                {quote !== undefined && (
                  <blockquote className="border-l-2 border-brand-200 pl-2 text-slate-800">{quote}</blockquote>
                )}
                <p className="line-clamp-4 text-slate-600">{s.content}</p>
              </li>
            );
          })}
        </ol>
      </details>
    </>
  );
}
