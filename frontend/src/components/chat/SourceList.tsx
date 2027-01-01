import { Link } from "react-router-dom";
import { ChevronRight } from "lucide-react";
import type { CitationCheck, SearchResultChunk } from "@/api/types";
import { useDocumentTitles } from "@/components/documents/useDocumentTitles";
import { sourceElementId } from "@/lib/answer";
import { formatLocation } from "@/lib/format";

interface SourceListProps {
  id: string;
  sources: SearchResultChunk[];
  check: CitationCheck | null;
}

/** Retrieved passages for an answer. Cited ones show the quote that supports the claim. */
export function SourceList({ id, sources, check }: SourceListProps) {
  const titles = useDocumentTitles();
  if (sources.length === 0) return null;
  const quotes = new Map(check?.citations.map((c) => [c.number, c.quote]));
  const invalid = check?.invalid_citations ?? [];
  return (
    <div className="mt-4 animate-rise space-y-3">
      {invalid.length > 0 && (
        <p className="text-caution" role="status">
          The model also cited {invalid.length === 1 ? "source" : "sources"} {invalid.join(", ")}, which{" "}
          {invalid.length === 1 ? "does" : "do"} not exist. Treat that part of the answer with caution.
        </p>
      )}
      <details className="group overflow-hidden rounded-xl border border-line bg-surface">
        <summary className="flex h-10 list-none items-center gap-2 px-3.5 text-ink-soft transition-colors select-none hover:bg-canvas hover:text-ink [&::-webkit-details-marker]:hidden">
          <ChevronRight className="size-3.5 transition-transform duration-200 group-open:rotate-90" aria-hidden />
          {sources.length} source{sources.length === 1 ? "" : "s"}
          {quotes.size > 0 && `, ${quotes.size} cited`}
        </summary>
        <ol className="divide-y divide-line border-t border-line">
          {sources.map((s, i) => {
            const quote = quotes.get(i + 1);
            return (
              <li
                key={s.chunk_id}
                id={sourceElementId(id, i + 1)}
                tabIndex={-1}
                className="flex gap-3 px-3.5 py-3.5 transition-colors duration-300 focus:bg-canvas focus:outline-none"
              >
                <SourceNumber number={i + 1} cited={quote !== undefined} />
                <div className="min-w-0 flex-1">
                  <p className="text-[0.8125rem] break-words text-ink-faint">
                    <Link to={`/documents/${s.document_id}`} className="font-medium text-ink underline-offset-4 hover:underline">
                      {titles.get(s.document_id) ?? "View document"}
                    </Link>
                    , {formatLocation(s)}
                  </p>
                  {quote !== undefined && (
                    <p className="mt-1.5 leading-relaxed text-ink">
                      <span className="marked">{quote}</span>
                    </p>
                  )}
                  <p className="mt-1.5 line-clamp-3 leading-relaxed text-ink-soft">{s.content}</p>
                </div>
              </li>
            );
          })}
        </ol>
      </details>
    </div>
  );
}

function SourceNumber({ number, cited }: { number: number; cited: boolean }) {
  return (
    <span
      className={`flex size-5 shrink-0 items-center justify-center rounded-md text-xs font-medium text-ink tabular-nums ${cited ? "bg-mark" : "bg-wash"}`}
    >
      {number}
    </span>
  );
}
