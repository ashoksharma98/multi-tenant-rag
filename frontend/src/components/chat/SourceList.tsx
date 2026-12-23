import { Link } from "react-router-dom";
import { FileText } from "lucide-react";
import type { CitationCheck, SearchResultChunk } from "@/api/types";
import { formatLocation } from "@/lib/format";

interface SourceListProps {
  sources: SearchResultChunk[];
  check: CitationCheck | null;
}

/** Retrieved chunks for an answer. Cited ones open with the quote that supports the claim. */
export function SourceList({ sources, check }: SourceListProps) {
  if (sources.length === 0) return null;
  const quotes = new Map(check?.citations.map((c) => [c.number, c.quote]));
  const invalid = check?.invalid_citations ?? [];
  return (
    <>
      {invalid.length > 0 && (
        <p className="mt-2 text-xs text-amber-700" role="status">
          The model also cited {invalid.map((n) => `[Chunk ${n}]`).join(", ")}, which was not among the retrieved sources.
          Treat that part of the answer with caution.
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
              <li key={s.chunk_id} className="space-y-1">
                <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                  <FileText className="size-3.5" aria-hidden />
                  <span>[Chunk {i + 1}]</span>
                  <Link to={`/documents/${s.document_id}`} className="text-brand-700 hover:underline">
                    View document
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
