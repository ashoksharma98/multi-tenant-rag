import type { CitationCheck } from "@/api/types";
import { cn } from "@/lib/cn";
import { parseAnswer, sourceElementId } from "@/lib/answer";

interface AnswerTextProps {
  text: string;
  /** Matches the SourceList that belongs to this answer. */
  listId: string;
  /** 0 if the sources aren't known, as in reopened chats: citations would point to nothing, so they are left out. */
  sourceCount: number;
  check: CitationCheck | null;
}

/** Opens the source list at one source. */
function showSource(listId: string, number: number) {
  const element = document.getElementById(sourceElementId(listId, number));
  element?.closest("details")?.setAttribute("open", "");
  element?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  element?.focus({ preventScroll: true });
}

/** An answer with **bold** and numbered citations. Everything is rendered as text, never as HTML. */
export function AnswerText({ text, listId, sourceCount, check }: AnswerTextProps) {
  return parseAnswer(text).map((part, i) => {
    if (part.type === "text") return part.bold ? <strong key={i}>{part.text}</strong> : <span key={i}>{part.text}</span>;
    if (sourceCount === 0) return null;
    return part.numbers.map((n) => {
      const exists = n >= 1 && n <= sourceCount;
      return (
        <button
          key={`${i}-${n}`}
          type="button"
          disabled={!exists}
          onClick={() => showSource(listId, n)}
          title={exists ? check?.citations.find((c) => c.number === n)?.quote : "This source does not exist"}
          aria-label={exists ? `Show source ${n}` : `Source ${n} does not exist`}
          className={cn(
            "ml-1 rounded px-1 align-text-top text-[0.65rem] leading-4 font-semibold",
            exists ? "bg-brand-50 text-brand-700 hover:bg-brand-100" : "bg-amber-100 text-amber-800 line-through"
          )}
        >
          {n}
        </button>
      );
    });
  });
}
