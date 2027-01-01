import { Link } from "react-router-dom";

/** Shown when the search found nothing relevant, so no AI answer was generated. */
export function RefusedNote() {
  return (
    <p className="mt-3 max-w-prose border-l-2 border-line-strong pl-3 text-ink-soft" role="status">
      Nothing in your documents matched this question closely enough, so the AI was not asked. Try other words, or check
      that the right file is in{" "}
      <Link to="/documents" className="text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink">
        Documents
      </Link>
      .
    </p>
  );
}
