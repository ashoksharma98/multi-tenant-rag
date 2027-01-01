import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { chatApi } from "@/api/chat";
import { ApiError } from "@/api/client";
import type { ChatMessageResultResponse, ChatSessionDetailResponse } from "@/api/types";
import { Composer } from "@/components/chat/Composer";
import { AnswerBlock, QuestionBubble, Thinking } from "@/components/chat/Messages";
import { AnswerText } from "@/components/chat/AnswerText";
import { RefusedNote } from "@/components/chat/RefusedNote";
import { SourceList } from "@/components/chat/SourceList";
import { Alert } from "@/components/ui/Alert";
import { Skeleton } from "@/components/ui/Skeleton";
import { useToast } from "@/components/ui/Toast";
import { useTitle } from "@/lib/useTitle";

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
  const opened = useRef(false);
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

  useTitle(title ?? "Chat");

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
    // Opening a chat jumps to its end; new messages scroll there.
    bottomRef.current?.scrollIntoView({ behavior: opened.current ? "smooth" : "instant", block: "end" });
    if (messageCount > 0) opened.current = true;
  }, [messageCount, pendingMessage]);

  function submit(text: string) {
    setDraft("");
    send.mutate(text);
  }

  if (isLoading) {
    return (
      <div className="mx-auto w-full max-w-2xl space-y-6 px-4 py-10" role="status" aria-label="Loading">
        <Skeleton className="ml-auto h-10 w-1/2 rounded-2xl" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-3/4" />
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
    <div className="flex h-full flex-col">
      <header className="flex h-14 shrink-0 items-center gap-1 border-b border-line px-4">
        <Link
          to="/chat"
          aria-label="All chats"
          className="-ml-2 flex size-9 items-center justify-center rounded-lg text-ink-soft hover:bg-wash md:hidden"
        >
          <ArrowLeft className="size-4" aria-hidden />
        </Link>
        <h1 className="truncate font-medium text-ink">{title}</h1>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto" aria-live="polite">
        <div className="mx-auto w-full max-w-2xl space-y-8 px-4 py-8">
          {session.messages.length === 0 && !pendingMessage && (
            <div className="animate-rise py-16 text-center">
              <p className="text-lg font-semibold tracking-tight text-ink">What do you want to know?</p>
              <p className="mt-1 text-ink-soft">Answers come only from your workspace&apos;s documents.</p>
            </div>
          )}
          {session.messages.map((m, i) => {
            const result = results[i];
            if (m.role === "user") return <QuestionBubble key={m.id}>{m.content}</QuestionBubble>;
            return (
              // Only a reply that just arrived is animated, not the whole history.
              <div key={m.id} className={result && "animate-rise"}>
                <AnswerBlock>
                  <AnswerText
                    text={m.content}
                    listId={`reply-${i}`}
                    sourceCount={result?.sources.length ?? 0}
                    check={result ?? null}
                  />
                </AnswerBlock>
                {result?.refused && <RefusedNote />}
                {result && <SourceList id={`reply-${i}`} sources={result.sources} check={result} />}
              </div>
            );
          })}
          {pendingMessage && (
            <div className="animate-rise space-y-8">
              <QuestionBubble>{pendingMessage}</QuestionBubble>
              <Thinking />
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      <div className="mx-auto w-full max-w-2xl shrink-0 px-4 pb-4">
        <Composer
          label="Message"
          placeholder="Ask about your documents"
          maxLength={MAX_MESSAGE_LENGTH}
          value={draft}
          onChange={setDraft}
          onSubmit={submit}
          busy={send.isPending}
          submitLabel="Send message"
          autoFocus
        />
      </div>
    </div>
  );
}
