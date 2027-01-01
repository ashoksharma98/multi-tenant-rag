import type { KeyboardEvent, ReactNode } from "react";
import { ArrowUp, Square } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Spinner } from "@/components/ui/Spinner";
import { cn } from "@/lib/cn";

interface ComposerProps {
  label: string;
  placeholder: string;
  maxLength: number;
  value: string;
  onChange: (value: string) => void;
  /** Called with the trimmed text, never while busy or empty. */
  onSubmit: (text: string) => void;
  busy: boolean;
  /** Turns the busy indicator into a stop button. */
  onStop?: () => void;
  submitLabel: string;
  /** Options shown beside the send button. */
  options?: ReactNode;
  autoFocus?: boolean;
}

/** The text box for chat, questions and searches. Enter sends, Shift+Enter starts a new line. */
export function Composer(props: ComposerProps) {
  const { label, placeholder, maxLength, value, onChange, onSubmit, busy, onStop, submitLabel, options, autoFocus } = props;
  const text = value.trim();

  function submit() {
    if (text && !busy) onSubmit(text);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      className={cn(
        "rounded-2xl border border-line-strong bg-surface transition-colors duration-150 focus-within:border-ink hover:border-ink-faint focus-within:hover:border-ink",
        !options && "flex items-end"
      )}
    >
      <textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        rows={1}
        maxLength={maxLength}
        placeholder={placeholder}
        aria-label={label}
        autoFocus={autoFocus}
        className={cn(
          "block field-sizing-content max-h-48 w-full min-w-0 resize-none bg-transparent px-4 pt-4 text-base text-ink placeholder:text-ink-faint focus:outline-none sm:text-sm",
          options ? "pb-1" : "pb-4"
        )}
      />
      <div className="flex shrink-0 items-center justify-between gap-2 p-2 pl-1.5">
        {options}
        {busy && onStop ? (
          <Button size="icon" onClick={onStop} aria-label="Stop">
            <Square className="size-3 fill-current" aria-hidden />
          </Button>
        ) : busy ? (
          <span className="flex size-9 items-center justify-center">
            <Spinner className="size-4" />
          </span>
        ) : (
          <Button type="submit" size="icon" disabled={!text} aria-label={submitLabel}>
            <ArrowUp className="size-4" aria-hidden />
          </Button>
        )}
      </div>
    </form>
  );
}
