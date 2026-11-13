import { MessageSquarePlus, MessagesSquare } from "lucide-react";
import { useCreateSession } from "@/components/chat/useCreateSession";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";

export function ChatEmptyState() {
  const createSession = useCreateSession();
  return (
    <div className="flex h-full items-center justify-center">
      <EmptyState
        icon={MessagesSquare}
        title="Chat with your documents"
        description="Start a conversation and get answers grounded in your uploaded documents, with sources."
        action={
          <Button onClick={() => createSession.mutate()} loading={createSession.isPending}>
            <MessageSquarePlus className="size-4" aria-hidden /> Start a conversation
          </Button>
        }
      />
    </div>
  );
}
