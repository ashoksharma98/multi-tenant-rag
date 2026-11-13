import { Link } from "react-router-dom";
import { FileText } from "lucide-react";
import type { SearchResultChunk } from "@/api/types";

/** Cited source chunks for a grounded answer, each linking to its document. */
export function SourceList({ sources }: { sources: SearchResultChunk[] }) {
  if (sources.length === 0) return null;
  return (
    <details className="mt-2 rounded-md border border-slate-200 bg-white text-sm">
      <summary className="cursor-pointer px-3 py-2 font-medium text-slate-600 select-none">
        {sources.length} source{sources.length === 1 ? "" : "s"}
      </summary>
      <ol className="space-y-2 border-t border-slate-100 p-3">
        {sources.map((s, i) => (
          <li key={s.chunk_id} className="space-y-1">
            <div className="flex items-center gap-1.5 text-xs text-slate-500">
              <FileText className="size-3.5" aria-hidden />
              <span>[Chunk {i + 1}]</span>
              <Link to={`/documents/${s.document_id}`} className="text-brand-700 hover:underline">
                View document
              </Link>
              <span>· segment {s.chunk_index + 1}</span>
            </div>
            <p className="line-clamp-4 text-slate-700">{s.content}</p>
          </li>
        ))}
      </ol>
    </details>
  );
}
