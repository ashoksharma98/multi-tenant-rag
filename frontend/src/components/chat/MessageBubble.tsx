import type { ReactNode } from "react";
import { Bot, User } from "lucide-react";
import type { ChatRole } from "@/api/types";
import { cn } from "@/lib/cn";

interface MessageBubbleProps {
  role: ChatRole;
  children: ReactNode;
}

/** Plain-text bubble. Content is rendered as text (never HTML), so model output can't inject markup. */
export function MessageBubble({ role, children }: MessageBubbleProps) {
  const isUser = role === "user";
  return (
    <div className={cn("flex gap-3", isUser && "flex-row-reverse")}>
      <div
        className={cn(
          "flex size-8 shrink-0 items-center justify-center rounded-full",
          isUser ? "bg-brand-600 text-white" : "bg-slate-200 text-slate-600"
        )}
        aria-hidden
      >
        {isUser ? <User className="size-4" /> : <Bot className="size-4" />}
      </div>
      <div
        className={cn(
          "max-w-[85%] rounded-lg px-4 py-2.5 text-sm whitespace-pre-wrap break-words",
          isUser ? "bg-brand-600 text-white" : "border border-slate-200 bg-white text-slate-800"
        )}
      >
        {children}
      </div>
    </div>
  );
}
