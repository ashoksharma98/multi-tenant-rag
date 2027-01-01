import { Fragment } from "react";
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

const LIST_MARKER = /^([ \t]*)[-*] (?=\S)/gm;

/** An answer with **bold**, bullets and numbered citations. Everything is rendered as text, never as HTML. */
export function AnswerText({ text, listId, sourceCount, check }: AnswerTextProps) {
  return parseAnswer(text.replace(LIST_MARKER, "$1• ")).map((part, i) => {
    if (part.type === "text") return part.bold ? <strong key={i} className="font-semibold">{part.text}</strong> : <span key={i}>{part.text}</span>;
    if (sourceCount === 0) return null;
    return part.numbers.map((n) => {
      const exists = n >= 1 && n <= sourceCount;
      return (
        <Fragment key={`${i}-${n}`}>
          {" "}
          <button
            type="button"
            disabled={!exists}
            onClick={() => showSource(listId, n)}
            title={exists ? check?.citations.find((c) => c.number === n)?.quote : "This source does not exist"}
            aria-label={exists ? `Show source ${n}` : `Source ${n} does not exist`}
            className={cn(
              "inline-block h-4 min-w-4 rounded px-1 text-center align-text-top text-[0.6875rem] leading-4 font-medium tabular-nums transition-colors duration-150",
              exists ? "bg-mark text-ink hover:bg-ink hover:text-white" : "bg-caution-wash text-caution line-through"
            )}
          >
            {/* Invisible, but copied: "A350-900 [2]" and not "A350-9002". */}
            <span className="text-[0px]">[</span>
            {n}
            <span className="text-[0px]">]</span>
          </button>
        </Fragment>
      );
    });
  });
}
