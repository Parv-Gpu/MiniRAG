import { useState } from "react";

const API_BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, "");

function AnswerWithCitations({ text, onSelectCitation }) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
      {parts.map((part, idx) => {
        const match = part.match(/^\[(\d+)\]$/);
        if (match) {
          const num = Number(match[1]);
          return (
            <button
              key={idx}
              type="button"
              onClick={() => onSelectCitation(num)}
              className="mx-0.5 inline-flex items-center rounded bg-indigo-100 px-1.5 py-0.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-200 cursor-pointer"
              title={`Jump to source [${num}]`}
            >
              [{num}]
            </button>
          );
        }
        return <span key={idx}>{part}</span>;
      })}
    </p>
  );
}

export default function App() {
  const [file, setFile] = useState(null);
  const [pastedText, setPastedText] = useState("");
  const [sourceName, setSourceName] = useState("");
  const [clearExisting, setClearExisting] = useState(false);

  const [indexing, setIndexing] = useState(false);
  const [indexError, setIndexError] = useState("");
  const [indexResult, setIndexResult] = useState(null);

  const [question, setQuestion] = useState("");
  const [querying, setQuerying] = useState(false);
  const [queryError, setQueryError] = useState("");
  const [queryResult, setQueryResult] = useState(null);
  const [activeCitation, setActiveCitation] = useState(null);

  async function handleIndex(e) {
    e.preventDefault();
    setIndexError("");
    setIndexResult(null);

    if (!file && !pastedText.trim()) {
      setIndexError("Select a file or paste some text to index.");
      return;
    }

    const formData = new FormData();
    if (file) {
      formData.append("file", file);
    } else {
      formData.append("text", pastedText);
    }
    if (sourceName.trim()) {
      formData.append("source_name", sourceName.trim());
    }
    formData.append("clear_existing", String(clearExisting));

    setIndexing(true);
    try {
      const res = await fetch(`${API_BASE}/index`, {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Indexing failed");
      }
      setIndexResult(data);
    } catch (err) {
      setIndexError(err.message || "Failed to connect to backend.");
    } finally {
      setIndexing(false);
    }
  }

  async function handleQuery(e) {
    e.preventDefault();
    setQueryError("");
    setActiveCitation(null);

    if (!question.trim()) {
      setQueryError("Enter a question.");
      return;
    }

    setQuerying(true);
    try {
      const res = await fetch(`${API_BASE}/query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: question.trim() }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Query failed");
      }
      setQueryResult(data);
    } catch (err) {
      setQueryError(err.message || "Failed to connect to backend.");
    } finally {
      setQuerying(false);
    }
  }

  function handleSelectCitation(num) {
    setActiveCitation(num);
    const el = document.getElementById(`citation-${num}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 py-8 px-4">
      <div className="mx-auto max-w-5xl space-y-6">
        <header className="border-b border-slate-200 pb-4">
          <h1 className="text-2xl font-bold text-slate-900">Mini RAG Prototype</h1>
          <p className="mt-1 text-sm text-slate-600">
            Gemini Embeddings · Qdrant Cloud · FlashRank Reranker · Groq LLM
          </p>
        </header>

        <div className="grid gap-6 lg:grid-cols-12">
          {/* Left: Document Indexing */}
          <section className="lg:col-span-5 rounded-lg border border-slate-200 bg-white p-5 shadow-xs space-y-4">
            <h2 className="text-base font-semibold text-slate-900">1. Index Knowledge Base</h2>

            <form onSubmit={handleIndex} className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Upload Document (.pdf, .txt, .md, .csv, .json)
                </label>
                <input
                  type="file"
                  accept=".pdf,.txt,.md,.csv,.json"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                  className="block w-full text-xs text-slate-600 file:mr-3 file:rounded file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-slate-700 hover:file:bg-slate-200"
                />
                {file && (
                  <button
                    type="button"
                    onClick={() => setFile(null)}
                    className="mt-1 text-xs text-rose-600 hover:underline"
                  >
                    Clear selected file ({file.name})
                  </button>
                )}
              </div>

              <div className="relative flex items-center">
                <div className="grow border-t border-slate-200" />
                <span className="mx-2 text-xs text-slate-400">OR</span>
                <div className="grow border-t border-slate-200" />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Paste Text
                </label>
                <textarea
                  rows={6}
                  value={pastedText}
                  onChange={(e) => setPastedText(e.target.value)}
                  disabled={Boolean(file)}
                  placeholder="Paste document text here..."
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none disabled:bg-slate-100"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Source Label (optional)
                </label>
                <input
                  type="text"
                  value={sourceName}
                  onChange={(e) => setSourceName(e.target.value)}
                  placeholder="e.g. Company Handbook"
                  className="w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={clearExisting}
                  onChange={(e) => setClearExisting(e.target.checked)}
                  className="rounded border-slate-300"
                />
                Replace existing Qdrant collection before indexing
              </label>

              <button
                type="submit"
                disabled={indexing}
                className="w-full rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                {indexing ? "Indexing..." : "Index Document"}
              </button>
            </form>

            {indexError && (
              <div className="rounded-md bg-rose-50 border border-rose-200 p-3 text-xs text-rose-700">
                {indexError}
              </div>
            )}

            {indexResult && (
              <div className="rounded-md bg-emerald-50 border border-emerald-200 p-3 text-xs text-emerald-900 space-y-1">
                <p className="font-semibold">Indexed: {indexResult.source}</p>
                <p>
                  Chunks: {indexResult.chunks_created} ({indexResult.chunk_size_tokens} tok /{" "}
                  {indexResult.chunk_overlap_tokens} overlap) · Tokens: {indexResult.total_tokens}
                </p>
                <p>
                  Time: {indexResult.timing_ms.total_ms} ms (Embed: {indexResult.timing_ms.embed_ms} ms, Qdrant:{" "}
                  {indexResult.timing_ms.qdrant_ms} ms)
                </p>
                <p>Est. Embedding Cost: ${indexResult.estimated_cost_usd.toFixed(6)}</p>
              </div>
            )}
          </section>

          {/* Right: Question & Answer */}
          <section className="lg:col-span-7 rounded-lg border border-slate-200 bg-white p-5 shadow-xs space-y-4">
            <h2 className="text-base font-semibold text-slate-900">2. Ask a Question</h2>

            <form onSubmit={handleQuery} className="flex gap-2">
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask a question grounded in your indexed documents..."
                className="grow rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={querying}
                className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
              >
                {querying ? "Thinking..." : "Ask"}
              </button>
            </form>

            {queryError && (
              <div className="rounded-md bg-rose-50 border border-rose-200 p-3 text-xs text-rose-700">
                {queryError}
              </div>
            )}

            {queryResult && (
              <div className="space-y-4">
                <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Answer
                    </span>
                    <span className="text-xs text-slate-500">{queryResult.models?.llm}</span>
                  </div>
                  <AnswerWithCitations
                    text={queryResult.answer}
                    onSelectCitation={handleSelectCitation}
                  />
                </div>

                {/* Timing and Token/Cost Estimates */}
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="rounded-md border border-slate-200 p-3 text-xs space-y-1">
                    <p className="font-semibold text-slate-700">Timing Breakdown</p>
                    <p className="text-slate-600">
                      Total: <span className="font-medium text-slate-900">{queryResult.timing_ms.total_ms} ms</span>
                    </p>
                    <p className="text-slate-500">
                      Embed {queryResult.timing_ms.embed_ms} · Retrieve {queryResult.timing_ms.retrieval_ms} · Rerank{" "}
                      {queryResult.timing_ms.rerank_ms} · LLM {queryResult.timing_ms.llm_ms} ms
                    </p>
                  </div>

                  <div className="rounded-md border border-slate-200 p-3 text-xs space-y-1">
                    <p className="font-semibold text-slate-700">Token & Cost Estimate</p>
                    <p className="text-slate-600">
                      Total Tokens:{" "}
                      <span className="font-medium text-slate-900">{queryResult.usage.total_tokens}</span>{" "}
                      (Prompt {queryResult.usage.prompt_tokens} / Comp {queryResult.usage.completion_tokens})
                    </p>
                    <p className="text-slate-500">
                      Est. Cost: ${queryResult.usage.estimated_cost_usd.toFixed(6)}
                    </p>
                  </div>
                </div>

                {/* Citations and Sources */}
                <div className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                    Sources & Reranked Citations ({queryResult.citations.length})
                  </h3>

                  {queryResult.citations.length === 0 ? (
                    <p className="text-xs text-slate-500">No source chunks retrieved.</p>
                  ) : (
                    <div className="space-y-2">
                      {queryResult.citations.map((c) => {
                        const isHighlighted = activeCitation === c.citation_id;
                        return (
                          <div
                            key={c.chunk_id || c.citation_id}
                            id={`citation-${c.citation_id}`}
                            className={`rounded-md border p-3 text-xs transition ${
                              isHighlighted
                                ? "border-indigo-500 bg-indigo-50/60"
                                : "border-slate-200 bg-white"
                            }`}
                          >
                            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-2">
                                <span className="rounded bg-slate-900 px-1.5 py-0.5 font-semibold text-white">
                                  [{c.citation_id}]
                                </span>
                                <span className="font-medium text-slate-900">{c.source}</span>
                                <span className="text-slate-500">
                                  Chunk {c.chunk_index}/{c.total_chunks}
                                </span>
                                {c.cited && (
                                  <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[11px] font-medium text-emerald-800">
                                    Cited
                                  </span>
                                )}
                              </div>
                              <div className="text-slate-500">
                                Rerank: {c.rerank_score} · Sim: {c.retrieval_score} · {c.token_count} tok
                              </div>
                            </div>
                            <p className="whitespace-pre-wrap text-slate-700 leading-relaxed">{c.text}</p>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
