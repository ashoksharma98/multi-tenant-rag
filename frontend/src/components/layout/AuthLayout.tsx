import type { ReactNode } from "react";
import { Logo } from "@/components/Logo";
import { useTitle } from "@/lib/useTitle";

interface AuthLayoutProps {
  title: string;
  subtitle?: string;
  children: ReactNode;
  footer?: ReactNode;
}

export function AuthLayout({ title, subtitle, children, footer }: AuthLayoutProps) {
  useTitle(title);
  return (
    <div className="grid min-h-dvh lg:grid-cols-2">
      <main className="flex flex-col px-6 py-6 sm:px-10 sm:py-8">
        <Logo />
        <div className="m-auto w-full max-w-sm animate-rise py-12">
          <h1 className="text-2xl font-semibold tracking-tight text-ink">{title}</h1>
          {subtitle && <p className="mt-1.5 text-ink-soft">{subtitle}</p>}
          <div className="mt-8">{children}</div>
          {footer && <p className="mt-6 text-ink-soft">{footer}</p>}
        </div>
      </main>
      <ProductExample />
    </div>
  );
}

const number = "inline-flex size-4 items-center justify-center rounded text-[0.625rem] font-semibold";

/** What the product does, shown with its own pieces: an answer, its citation and the passage behind it. */
function ProductExample() {
  return (
    <aside className="m-3 hidden flex-col justify-between rounded-2xl bg-ink p-12 text-white lg:flex">
      <div className="my-auto w-full max-w-md self-center">
        <p className="ml-auto w-fit animate-rise rounded-2xl bg-white/10 px-4 py-2.5 [animation-delay:200ms]">
          How long do customers have to return an item?
        </p>
        <p className="mt-6 animate-rise text-base leading-relaxed [animation-delay:600ms]">
          Customers can return an item within 30 days of delivery
          <span className={`${number} ml-1.5 bg-mark align-text-top text-ink`}>1</span>
        </p>
        <div className="mt-6 animate-rise rounded-xl bg-surface p-4 text-ink [animation-delay:1000ms]">
          <p className="flex items-center gap-2 text-[0.8125rem] text-ink-faint">
            <span className={`${number} bg-wash text-ink`}>1</span>
            returns-policy.pdf, page 2
          </p>
          <p className="mt-2 leading-relaxed text-ink-soft">
            Unworn items in their original packaging are accepted.{" "}
            <span className="marked animate-highlight text-ink [animation-delay:1500ms]">
              Returns are accepted within 30 days of delivery.
            </span>{" "}
            Refunds go to the original payment method.
          </p>
        </div>
      </div>
      <div>
        <p className="text-xl font-semibold tracking-tight">Answers you can check.</p>
        <p className="mt-1.5 max-w-md text-white/70">
          Every source is one click away, and when your documents don&apos;t cover a question, it tells you.
        </p>
      </div>
    </aside>
  );
}
