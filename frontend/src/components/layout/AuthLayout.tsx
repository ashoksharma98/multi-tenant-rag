import type { ReactNode } from "react";
import { Sparkles } from "lucide-react";
import { Card, CardBody } from "@/components/ui/Card";

interface AuthLayoutProps {
  title: string;
  subtitle?: string;
  children: ReactNode;
  footer?: ReactNode;
}

export function AuthLayout({ title, subtitle, children, footer }: AuthLayoutProps) {
  return (
    <div className="flex min-h-full items-center justify-center px-4 py-10">
      <div className="w-full max-w-sm space-y-5">
        <div className="flex flex-col items-center gap-2 text-center">
          <div className="flex size-10 items-center justify-center rounded-lg bg-brand-600 text-white">
            <Sparkles className="size-5" aria-hidden />
          </div>
          <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
          {subtitle && <p className="text-sm text-slate-500">{subtitle}</p>}
        </div>
        <Card>
          <CardBody className="space-y-4">{children}</CardBody>
        </Card>
        {footer && <p className="text-center text-sm text-slate-500">{footer}</p>}
      </div>
    </div>
  );
}
