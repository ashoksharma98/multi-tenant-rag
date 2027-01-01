import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Search, Sparkles, Square } from "lucide-react";
import { searchApi } from "@/api/search";
import { streamRagChat } from "@/api/rag";
import type { CitationCheck, SearchResultChunk } from "@/api/types";
import { AnswerText } from "@/components/chat/AnswerText";
import { RefusedNote } from "@/components/chat/RefusedNote";
import { SourceList } from "@/components/chat/SourceList";
import { useDocumentTitles } from "@/components/documents/useDocumentTitles";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card, CardBody } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Field, Select, Textarea } from "@/components/ui/Input";
import { cn } from "@/lib/cn";
import { formatLocation } from "@/lib/format";

type Tab = "ask" | "search";

export function ExplorePage() {
  const [tab, setTab] = useState<Tab>("ask");

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Explore</h1>
        <p className="text-sm text-slate-500">Ask a one-off question, or inspect raw search results.</p>
      </div>

      <div role="tablist" aria-label="Explore mode" className="inline-flex rounded-md border border-slate-200 bg-white p-0.5">
        {(
          [
            ["ask", "Ask AI", Sparkles],
            ["search", "Search", Search],
          ] as const
        ).map(([key, label, Icon]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={cn(
              "inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-sm font-medium",
              tab === key ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-100"
            )}
          >
            <Icon className="size-4" aria-hidden /> {label}
          </button>
        ))}
      </div>

      {tab === "ask" ? <AskPanel /> : <SearchPanel />}
    </div>
  );
}

function TopKSelect({ id, value, onChange, max }: { id: string; value: number; onChange: (n: number) => void; max: number }) {
  return (
    <Select id={id} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-24">
      {Array.from({ length: max }, (_, i) => i + 1).map((n) => (
        <option key={n} value={n}>
          {n}
        </option>
      ))}
    </Select>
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

  async function ask(e: FormEvent) {
    e.preventDefault();
    const text = query.trim();
    if (!text || streaming) return;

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
    <div className="space-y-4">
      <Card>
        <CardBody>
          <form onSubmit={ask} className="space-y-4">
            <Field label="Question">
              {(p) => (
                <Textarea
                  {...p}
                  rows={3}
                  maxLength={4000}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="What would you like to know about your documents?"
                />
              )}
            </Field>
            <div className="flex flex-wrap items-end justify-between gap-3">
              <Field label="Sources to retrieve">{(p) => <TopKSelect id={p.id} value={topK} onChange={setTopK} max={10} />}</Field>
              {streaming ? (
                <Button variant="secondary" onClick={() => abortRef.current?.abort()}>
                  <Square className="size-3.5" aria-hidden /> Stop
                </Button>
              ) : (
                <Button type="submit" disabled={!query.trim()}>
                  <Sparkles className="size-4" aria-hidden /> Ask
                </Button>
              )}
            </div>
          </form>
        </CardBody>
      </Card>

      {error && <Alert>{error}</Alert>}

      {asked && !error && (
        <Card>
          <CardBody>
            <p className="text-sm whitespace-pre-wrap text-slate-800" aria-live="polite">
              {answer ? (
                <AnswerText text={answer} listId={listId} sourceCount={sources.length} check={check} />
              ) : (
                streaming && "Thinking…"
              )}
              {streaming && answer && <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-slate-400 align-middle" />}
            </p>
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
    mutationFn: () => searchApi.search(query.trim(), topK),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["tenant", "credits"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics"] });
    },
  });

  return (
    <div className="space-y-4">
      <Card>
        <CardBody>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (query.trim()) search.mutate();
            }}
            className="space-y-4"
          >
            <Field label="Search query">
              {(p) => (
                <Textarea
                  {...p}
                  rows={2}
                  maxLength={1000}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Keywords or a natural-language phrase"
                />
              )}
            </Field>
            <div className="flex flex-wrap items-end justify-between gap-3">
              <Field label="Results">{(p) => <TopKSelect id={p.id} value={topK} onChange={setTopK} max={20} />}</Field>
              <Button type="submit" loading={search.isPending} disabled={!query.trim()}>
                <Search className="size-4" aria-hidden /> Search
              </Button>
            </div>
          </form>
        </CardBody>
      </Card>

      {search.error && <Alert>{search.error.message}</Alert>}

      {search.data &&
        (search.data.results.length === 0 ? (
          <Card>
            <EmptyState icon={Search} title="No matches" description="Try different keywords, or upload more documents." />
          </Card>
        ) : (
          <ol className="space-y-3">
            {search.data.results.map((r, i) => (
              <li key={r.chunk_id}>
                <Card>
                  <CardBody className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                      <span>
                        #{i + 1} · {formatLocation(r)} ·{" "}
                        <Link to={`/documents/${r.document_id}`} className="text-brand-700 hover:underline">
                          {titles.get(r.document_id) ?? "View document"}
                        </Link>
                      </span>
                      <span title="Rank fusion score. If the server reranks results, their order can differ from this score.">score {r.score.toFixed(4)}</span>
                    </div>
                    <p className="text-sm whitespace-pre-wrap text-slate-700">{r.content}</p>
                  </CardBody>
                </Card>
              </li>
            ))}
          </ol>
        ))}
    </div>
  );
}
