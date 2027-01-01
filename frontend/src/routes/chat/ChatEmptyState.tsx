import { MessagesSquare } from "lucide-react";
import { useCreateSession } from "@/components/chat/useCreateSession";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { cn } from "@/lib/cn";
import { useTitle } from "@/lib/useTitle";

export function ChatEmptyState({ className }: { className?: string }) {
  useTitle("Chat");
  const createSession = useCreateSession();
  return (
    <div className={cn("flex h-full items-center justify-center", className)}>
      <EmptyState
        icon={MessagesSquare}
        title="Chat with your documents"
        description="Ask in your own words, then follow up. Each answer shows the passages it came from."
        action={
          <Button onClick={() => createSession.mutate()} loading={createSession.isPending}>
            Start a chat
          </Button>
        }
      />
    </div>
  );
}
