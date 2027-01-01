import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Navigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SendHorizontal } from "lucide-react";
import { chatApi } from "@/api/chat";
import { ApiError } from "@/api/client";
import type { ChatMessageResultResponse, ChatSessionDetailResponse } from "@/api/types";
import { MessageBubble } from "@/components/chat/MessageBubble";
import { AnswerText } from "@/components/chat/AnswerText";
import { RefusedNote } from "@/components/chat/RefusedNote";
import { SourceList } from "@/components/chat/SourceList";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Spinner } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Input";
import { useToast } from "@/components/ui/Toast";

const MAX_MESSAGE_LENGTH = 4000; // must match ChatMessageRequest.message max_length

/** Remount per session so draft text, pending state and sources never leak across conversations. */
export function ChatSessionView() {
  const { sessionId } = useParams();
  if (!sessionId) return <Navigate to="/chat" replace />;
  return <SessionBody key={sessionId} sessionId={sessionId} />;
}

function SessionBody({ sessionId }: { sessionId: string }) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const bottomRef = useRef<HTMLDivElement>(null);
  const [draft, setDraft] = useState("");
  const [pendingMessage, setPendingMessage] = useState<string | null>(null);
  // History from the API doesn't carry sources, so keep those of this visit's
  // replies here, by position in the conversation.
  const [results, setResults] = useState<Record<number, ChatMessageResultResponse>>({});

  const queryKey = ["chat", "session", sessionId];
  const { data: session, isLoading, error } = useQuery({
    queryKey,
    queryFn: () => chatApi.getSession(sessionId),
    retry: (count, err) => !(err instanceof ApiError && err.status === 404) && count < 1,
  });

  // The server names a chat after its first question. The list is reloaded after every reply.
  const { data: sessions } = useQuery({ queryKey: ["chat", "sessions"], queryFn: chatApi.listSessions });
  const title = sessions?.find((s) => s.id === sessionId)?.title ?? session?.title;

  const send = useMutation({
    mutationFn: (message: string) => chatApi.sendMessage(sessionId, message),
    onMutate: (message) => setPendingMessage(message),
    onSuccess: (result) => {
      const position = queryClient.getQueryData<ChatSessionDetailResponse>(queryKey)?.messages.length;
      if (position !== undefined) setResults((old) => ({ ...old, [position + 1]: result })); // after the question
      // Append locally so the new turn appears instantly with no refetch flicker.
      queryClient.setQueryData<ChatSessionDetailResponse>(queryKey, (old) => {
        if (!old) return old;
        const now = new Date().toISOString();
        return {
          ...old,
          messages: [
            ...old.messages,
            { id: `local-u-${old.messages.length}`, role: "user", content: result.user_message, created_at: now },
            { id: `local-a-${old.messages.length}`, role: "assistant", content: result.assistant_response, created_at: now },
          ],
        };
      });
      void queryClient.invalidateQueries({ queryKey: ["chat", "sessions"] });
      void queryClient.invalidateQueries({ queryKey: ["tenant", "credits"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics"] });
    },
    onError: (err, message) => {
      toast.error(err.message);
      setDraft((current) => current || message); // give the text back so it isn't lost
    },
    onSettled: () => setPendingMessage(null),
  });

  const messageCount = session?.messages.length ?? 0;
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messageCount, pendingMessage]);

  function submit() {
    const text = draft.trim();
    if (!text || send.isPending) return;
    setDraft("");
    send.mutate(text);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  }

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner className="size-6" />
      </div>
    );
  }
  if (error instanceof ApiError && error.status === 404) return <Navigate to="/chat" replace />;
  if (error || !session) {
    return (
      <div className="p-4">
        <Alert>{error?.message ?? "Could not load this conversation."}</Alert>
      </div>
    );
  }

  return (
    <div className="flex h-full max-h-[calc(100vh-8rem)] min-h-[32rem] flex-col">
      <header className="border-b border-slate-200 bg-white px-4 py-3">
        <h1 className="truncate text-sm font-semibold text-slate-900">{title}</h1>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
        {session.messages.length === 0 && !pendingMessage && (
          <p className="py-10 text-center text-sm text-slate-400">Ask a question about your documents.</p>
        )}
        {session.messages.map((m, i) => {
          const result = results[i];
          return (
            <div key={m.id}>
              <MessageBubble role={m.role}>
                {m.role === "user" ? (
                  m.content
                ) : (
                  <AnswerText
                    text={m.content}
                    listId={`reply-${i}`}
                    sourceCount={result?.sources.length ?? 0}
                    check={result ?? null}
                  />
                )}
              </MessageBubble>
              {result && (
                <div className="pl-11">
                  {result.refused && <RefusedNote />}
                  <SourceList id={`reply-${i}`} sources={result.sources} check={result} />
                </div>
              )}
            </div>
          );
        })}
        {pendingMessage && (
          <>
            <MessageBubble role="user">{pendingMessage}</MessageBubble>
            <MessageBubble role="assistant">
              <span className="inline-flex items-center gap-2 text-slate-400">
                <Spinner className="size-4" /> Thinking…
              </span>
            </MessageBubble>
          </>
        )}
        <div ref={bottomRef} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className="flex items-end gap-2 border-t border-slate-200 bg-white p-3"
      >
        <Textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          maxLength={MAX_MESSAGE_LENGTH}
          placeholder="Ask a question… (Enter to send, Shift+Enter for a new line)"
          aria-label="Message"
          className="resize-none"
        />
        <Button type="submit" disabled={!draft.trim()} loading={send.isPending} aria-label="Send message">
          <SendHorizontal className="size-4" aria-hidden />
        </Button>
      </form>
    </div>
  );
}
