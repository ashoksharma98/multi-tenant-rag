import { Link } from "react-router-dom";

/** Shown when the search found nothing relevant, so no AI answer was generated. */
export function RefusedNote() {
  return (
    <p className="mt-2 text-xs text-slate-500" role="status">
      Nothing in your documents matched this question closely enough, so the AI was not asked. Try other words, or check
      that the right file is in{" "}
      <Link to="/documents" className="text-brand-700 hover:underline">
        Documents
      </Link>
      .
    </p>
  );
}
