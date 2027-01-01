import { useId, useState, type ComponentProps, type ReactNode } from "react";
import { Eye, EyeOff } from "lucide-react";
import { cn } from "@/lib/cn";

const controlClasses =
  "block h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink transition-colors duration-150 " +
  "placeholder:text-ink-faint hover:border-ink-faint focus:border-ink focus:outline-none aria-invalid:border-critical";

export function Input({ className, ...rest }: ComponentProps<"input">) {
  return <input className={cn(controlClasses, className)} {...rest} />;
}

export function PasswordInput({ className, ...rest }: Omit<ComponentProps<"input">, "type">) {
  const [visible, setVisible] = useState(false);
  const Icon = visible ? EyeOff : Eye;
  return (
    <div className="relative">
      <input type={visible ? "text" : "password"} className={cn(controlClasses, "pr-10", className)} {...rest} />
      <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? "Hide password" : "Show password"}
        className="absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-lg text-ink-faint transition-colors hover:text-ink"
      >
        <Icon className="size-4" aria-hidden />
      </button>
    </div>
  );
}

interface FieldProps {
  label: string;
  error?: string;
  hint?: string;
  children: (props: { id: string; "aria-invalid": boolean; "aria-describedby"?: string }) => ReactNode;
}

/** Label + control + error/hint, wired together for accessibility. */
export function Field({ label, error, hint, children }: FieldProps) {
  const id = useId();
  const messageId = `${id}-msg`;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-[0.8125rem] font-medium text-ink">
        {label}
      </label>
      {children({
        id,
        "aria-invalid": Boolean(error),
        "aria-describedby": error || hint ? messageId : undefined,
      })}
      {(error ?? hint) && (
        <p
          key={error ? "error" : "hint"}
          id={messageId}
          className={cn("text-[0.8125rem]", error ? "animate-rise text-critical" : "text-ink-faint")}
        >
          {error ?? hint}
        </p>
      )}
    </div>
  );
}
