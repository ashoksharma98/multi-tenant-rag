import type { ReactNode } from "react";

/** Pass model output as text or through AnswerText, never as HTML, so it can't inject markup. */
export function QuestionBubble({ children }: { children: ReactNode }) {
  return (
    <p className="ml-auto w-fit max-w-[85%] rounded-2xl bg-wash px-4 py-2.5 leading-relaxed break-words whitespace-pre-wrap text-ink">
      {children}
    </p>
  );
}

export function AnswerBlock({ children }: { children: ReactNode }) {
  return <div className="text-[0.9375rem] leading-relaxed break-words whitespace-pre-wrap text-ink">{children}</div>;
}

/** Shown until the first words of an answer arrive. */
export function Thinking() {
  return (
    <p className="animate-breathe text-[0.9375rem] text-ink-soft" role="status">
      Reading your documents…
    </p>
  );
}
