import { NavLink, Outlet, useMatch, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageSquarePlus, Trash2 } from "lucide-react";
import { chatApi } from "@/api/chat";
import { useCreateSession } from "@/components/chat/useCreateSession";
import { Button } from "@/components/ui/Button";
import { Spinner } from "@/components/ui/Spinner";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/lib/cn";

export function ChatLayout() {
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const activeMatch = useMatch("/chat/:sessionId");
  const createSession = useCreateSession();

  const { data: sessions, isLoading } = useQuery({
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
  });

  return (
    <div className="flex h-full min-h-[32rem] flex-col gap-4 md:flex-row">
      <aside className="flex shrink-0 flex-col rounded-lg border border-slate-200 bg-white md:w-64">
        <div className="border-b border-slate-100 p-3">
          <Button className="w-full" onClick={() => createSession.mutate()} loading={createSession.isPending}>
            <MessageSquarePlus className="size-4" aria-hidden /> New chat
          </Button>
        </div>
        <div className="max-h-48 min-h-0 flex-1 overflow-y-auto p-2 md:max-h-none">
          {isLoading ? (
            <div className="flex justify-center py-6">
              <Spinner />
            </div>
          ) : !sessions || sessions.length === 0 ? (
            <p className="px-2 py-4 text-center text-xs text-slate-400">No conversations yet.</p>
          ) : (
            <ul className="space-y-0.5">
              {sessions.map((s) => (
                <li key={s.id} className="group relative">
                  <NavLink
                    to={`/chat/${s.id}`}
                    className={({ isActive }) =>
                      cn(
                        "block truncate rounded-md py-2 pr-9 pl-3 text-sm",
                        isActive ? "bg-brand-50 font-medium text-brand-700" : "text-slate-600 hover:bg-slate-100"
                      )
                    }
                  >
                    {s.title}
                  </NavLink>
                  <button
                    type="button"
                    aria-label={`Delete conversation ${s.title}`}
                    disabled={remove.isPending}
                    onClick={() => {
                      if (window.confirm("Delete this conversation? This cannot be undone.")) remove.mutate(s.id);
                    }}
                    className="absolute top-1/2 right-1.5 -translate-y-1/2 rounded p-1 text-slate-400 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 hover:text-red-600"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>

      <section className="min-h-0 min-w-0 flex-1 rounded-lg border border-slate-200 bg-slate-50">
        <Outlet />
      </section>
    </div>
  );
}
