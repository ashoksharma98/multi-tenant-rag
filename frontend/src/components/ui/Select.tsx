import { Select as Radix } from "radix-ui";
import { Check, ChevronDown } from "lucide-react";

interface NumberSelectProps {
  /** Read out by screen readers and shown in front of the value. */
  label: string;
  value: number;
  options: number[];
  onChange: (value: number) => void;
}

/** A small "Label 5 ⌄" picker. */
export function NumberSelect({ label, value, options, onChange }: NumberSelectProps) {
  return (
    <Radix.Root value={String(value)} onValueChange={(v) => onChange(Number(v))}>
      <Radix.Trigger
        aria-label={label}
        className="group inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[0.8125rem] text-ink-soft transition-colors hover:bg-wash hover:text-ink data-[state=open]:bg-wash"
      >
        <span>{label}</span>
        <span className="font-medium text-ink tabular-nums">
          <Radix.Value />
        </span>
        <ChevronDown
          className="size-3.5 text-ink-faint transition-transform duration-200 group-data-[state=open]:rotate-180"
          aria-hidden
        />
      </Radix.Trigger>
      <Radix.Portal>
        <Radix.Content
          position="popper"
          align="end"
          sideOffset={6}
          className="z-50 max-h-72 min-w-24 origin-(--radix-select-content-transform-origin) overflow-hidden rounded-xl border border-line bg-surface p-1 shadow-overlay data-[state=closed]:animate-pop-out data-[state=open]:animate-pop-in"
        >
          <Radix.Viewport>
            {options.map((n) => (
              <Radix.Item
                key={n}
                value={String(n)}
                className="flex h-8 cursor-pointer items-center justify-between gap-4 rounded-lg px-2.5 text-sm tabular-nums outline-none select-none data-highlighted:bg-wash"
              >
                <Radix.ItemText>{n}</Radix.ItemText>
                <Radix.ItemIndicator>
                  <Check className="size-3.5" aria-hidden />
                </Radix.ItemIndicator>
              </Radix.Item>
            ))}
          </Radix.Viewport>
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}
