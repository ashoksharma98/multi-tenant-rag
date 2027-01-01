import { useState } from "react";
import { NavLink, Outlet, useMatch, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SquarePen, Trash2 } from "lucide-react";
import { chatApi } from "@/api/chat";
import type { ChatSessionResponse } from "@/api/types";
import { useCreateSession } from "@/components/chat/useCreateSession";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { Skeleton } from "@/components/ui/Skeleton";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/lib/cn";
import { ChatEmptyState } from "./ChatEmptyState";

export function ChatLayout() {
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const activeMatch = useMatch("/chat/:sessionId");
  const createSession = useCreateSession();

  // Kept after the dialog closes, so that its text stays while it fades out.
  const [toDelete, setToDelete] = useState<ChatSessionResponse | null>(null);
  const [confirming, setConfirming] = useState(false);

  const { data: sessions, error } = useQuery({
    queryKey: ["chat", "sessions"],
    queryFn: chatApi.listSessions,
  });

  const remove = useMutation({
    mutationFn: chatApi.deleteSession,
    onSuccess: (_data, deletedId) => {
      void queryClient.invalidateQueries({ queryKey: ["chat", "sessions"] });
      queryClient.removeQueries({ queryKey: ["chat", "session", deletedId] });
      if (activeMatch?.params.sessionId === deletedId) navigate("/chat", { replace: true });
    },
    onError: (err) => toast.error(err.message),
    onSettled: () => setConfirming(false),
  });

  return (
    <div className="flex h-full animate-fade-in">
      {/* Small screens show either the list or a conversation. */}
      <aside className={cn("w-full shrink-0 flex-col border-line md:flex md:w-64 md:border-r", activeMatch ? "hidden" : "flex")}>
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-line pr-2.5 pl-4">
          <h2 className="font-medium text-ink">Chats</h2>
          <Button
            variant="ghost"
            size="icon"
            aria-label="New chat"
            title="New chat"
            onClick={() => createSession.mutate()}
            loading={createSession.isPending}
          >
            <SquarePen className="size-4" aria-hidden />
          </Button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {error ? (
            <Alert>{error.message}</Alert>
          ) : !sessions ? (
            <div className="space-y-4 p-2.5" role="status" aria-label="Loading">
              <Skeleton className="h-4 w-4/5" />
              <Skeleton className="h-4 w-3/5" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          ) : sessions.length === 0 ? (
            <ChatEmptyState className="md:hidden" />
          ) : (
            <ul className="space-y-0.5">
              {sessions.map((s) => (
                <li key={s.id} className="group relative">
                  <NavLink
                    to={`/chat/${s.id}`}
                    title={s.title}
                    className={({ isActive }) =>
                      cn(
                        "block truncate rounded-lg py-2 pr-9 pl-2.5 transition-colors duration-150",
                        isActive ? "bg-wash font-medium text-ink" : "text-ink-soft hover:bg-wash/60 hover:text-ink"
                      )
                    }
                  >
                    {s.title}
                  </NavLink>
                  <button
                    type="button"
                    aria-label={`Delete chat ${s.title}`}
                    onClick={() => {
                      setToDelete(s);
                      setConfirming(true);
                    }}
                    className="absolute top-1/2 right-1 -translate-y-1/2 rounded-md p-1.5 text-ink-faint transition hover:text-critical pointer-fine:opacity-0 pointer-fine:group-hover:opacity-100 pointer-fine:focus-visible:opacity-100"
                  >
                    <Trash2 className="size-3.5" aria-hidden />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>

      <section className={cn("min-w-0 flex-1 md:block", !activeMatch && "hidden")}>
        <Outlet />
      </section>

      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Delete this chat?"
        description={`"${toDelete?.title}" and its messages will be removed. This can't be undone.`}
        confirmLabel="Delete chat"
        loading={remove.isPending}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
      />
    </div>
  );
}
