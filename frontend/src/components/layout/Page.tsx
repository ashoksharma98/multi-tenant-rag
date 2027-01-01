import type { ReactNode } from "react";
import { useTitle } from "@/lib/useTitle";

interface PageProps {
  title: string;
  description?: ReactNode;
  /** Above the title, such as a link back. */
  before?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}

/** The frame of every screen except chat, which uses the full height. */
export function Page({ title, description, before, actions, children }: PageProps) {
  useTitle(title);
  return (
    <div className="mx-auto max-w-5xl animate-rise px-4 py-6 sm:px-8 sm:py-10">
      {before && <div className="mb-4">{before}</div>}
      <header className="mb-8 flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight break-words text-ink">{title}</h1>
          {description && <div className="mt-1 text-ink-soft">{description}</div>}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </header>
      <div className="space-y-6">{children}</div>
    </div>
  );
}
