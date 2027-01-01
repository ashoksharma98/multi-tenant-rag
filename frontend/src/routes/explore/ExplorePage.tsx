import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Tabs } from "radix-ui";
import { Search } from "lucide-react";
import { searchApi } from "@/api/search";
import { streamRagChat } from "@/api/rag";
import type { CitationCheck, SearchResultChunk } from "@/api/types";
import { AnswerBlock, Thinking } from "@/components/chat/Messages";
import { AnswerText } from "@/components/chat/AnswerText";
import { Composer } from "@/components/chat/Composer";
import { RefusedNote } from "@/components/chat/RefusedNote";
import { SourceList } from "@/components/chat/SourceList";
import { useDocumentTitles } from "@/components/documents/useDocumentTitles";
import { Page } from "@/components/layout/Page";
import { Alert } from "@/components/ui/Alert";
import { Card, CardBody } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { NumberSelect } from "@/components/ui/Select";
import { formatLocation } from "@/lib/format";

const upTo = (max: number) => Array.from({ length: max }, (_, i) => i + 1);

const tabClasses =
  "relative h-10 text-ink-soft transition-colors hover:text-ink data-[state=active]:font-medium data-[state=active]:text-ink " +
  "after:absolute after:inset-x-0 after:-bottom-px after:h-0.5 after:scale-x-0 after:bg-ink after:transition-transform after:duration-250 after:ease-out data-[state=active]:after:scale-x-100";

export function ExplorePage() {
  return (
    <Page title="Explore" description="Ask a single question, or search the text of your documents.">
      <Tabs.Root defaultValue="ask">
        <Tabs.List aria-label="Explore mode" className="mb-6 flex gap-6 border-b border-line">
          <Tabs.Trigger value="ask" className={tabClasses}>
            Ask
          </Tabs.Trigger>
          <Tabs.Trigger value="search" className={tabClasses}>
            Search
          </Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="ask" className="animate-fade-in focus:outline-none">
          <AskPanel />
        </Tabs.Content>
        <Tabs.Content value="search" className="animate-fade-in focus:outline-none">
          <SearchPanel />
        </Tabs.Content>
      </Tabs.Root>
    </Page>
  );
}

function AskPanel() {
  const queryClient = useQueryClient();
  const abortRef = useRef<AbortController | null>(null);
  const listId = useId();
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [answer, setAnswer] = useState("");
  const [sources, setSources] = useState<SearchResultChunk[]>([]);
  const [check, setCheck] = useState<CitationCheck | null>(null);
  const [refused, setRefused] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);

  // Cancel any in-flight stream if the user navigates away.
  useEffect(() => () => abortRef.current?.abort(), []);

  async function ask(text: string) {
    const controller = new AbortController();
    abortRef.current = controller;
    setAnswer("");
    setSources([]);
    setCheck(null);
    setRefused(false);
    setError(null);
    setAsked(true);
    setStreaming(true);

    await streamRagChat(
      text,
      topK,
      {
        onSources: setSources,
        onToken: (t) => setAnswer((prev) => prev + t),
        onCitations: setCheck,
        onDone: (result) => setRefused(result.refused),
        onError: setError,
      },
      controller.signal
    );

    setStreaming(false);
    void queryClient.invalidateQueries({ queryKey: ["tenant", "credits"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics"] });
  }

  return (
    <div className="space-y-6">
      <Composer
        label="Question"
        placeholder="Ask about your documents"
        maxLength={4000}
        value={query}
        onChange={setQuery}
        onSubmit={(text) => void ask(text)}
        busy={streaming}
        onStop={() => abortRef.current?.abort()}
        submitLabel="Ask"
        options={<NumberSelect label="Sources" value={topK} options={upTo(10)} onChange={setTopK} />}
      />

      {error && <Alert>{error}</Alert>}

      {asked && !error && (
        <Card className="animate-rise">
          <CardBody>
            <div aria-live="polite">
              {answer ? (
                <AnswerBlock>
                  <AnswerText text={answer} listId={listId} sourceCount={sources.length} check={check} />
                  {streaming && <span className="ml-1 inline-block h-4 w-0.5 animate-breathe bg-ink align-text-bottom" />}
                </AnswerBlock>
              ) : streaming ? (
                <Thinking />
              ) : (
                <p className="text-ink-soft">Stopped before the answer started.</p>
              )}
            </div>
            {refused && <RefusedNote />}
            {!streaming && <SourceList id={listId} sources={sources} check={check} />}
          </CardBody>
        </Card>
      )}
    </div>
  );
}

function SearchPanel() {
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);

  const titles = useDocumentTitles();

  const search = useMutation({
    mutationFn: (text: string) => searchApi.search(text, topK),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["tenant", "credits"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics"] });
    },
  });

  return (
    <div className="space-y-6">
      <Composer
        label="Search query"
        placeholder="Search by keyword or phrase"
        maxLength={1000}
        value={query}
        onChange={setQuery}
        onSubmit={(text) => search.mutate(text)}
        busy={search.isPending}
        submitLabel="Search"
        options={<NumberSelect label="Results" value={topK} options={upTo(20)} onChange={setTopK} />}
      />

      {search.error && <Alert>{search.error.message}</Alert>}

      {search.data && (
        <Card className="animate-rise overflow-hidden">
          {search.data.results.length === 0 ? (
            <EmptyState icon={Search} title="No matches" description="Try other words, or add more documents." />
          ) : (
            <ol className="divide-y divide-line">
              {search.data.results.map((r, i) => (
                <li key={r.chunk_id} className="flex gap-4 px-5 py-4">
                  <span className="w-5 shrink-0 text-right font-medium text-ink tabular-nums">{i + 1}</span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap justify-between gap-x-4 text-[0.8125rem] text-ink-faint">
                      <span className="min-w-0 break-words">
                        <Link to={`/documents/${r.document_id}`} className="font-medium text-ink underline-offset-4 hover:underline">
                          {titles.get(r.document_id) ?? "View document"}
                        </Link>
                        , {formatLocation(r)}
                      </span>
                      <span
                        className="tabular-nums"
                        title="How highly the result ranked. If the server reranks results, their order can differ from this score."
                      >
                        Score {r.score.toFixed(4)}
                      </span>
                    </div>
                    <p className="mt-1.5 max-w-prose leading-relaxed break-words whitespace-pre-wrap text-ink-soft">{r.content}</p>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </Card>
      )}
    </div>
  );
}
