import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  Database,
  FileText,
  Layers,
  Mail,
  Search,
  ShieldCheck,
  Table2,
  X,
} from "lucide-react";
import { type Preview, type Result } from "./api";
import "./showcase.css";

type Overview = {
  documents: { title: string; version: number; passages: number }[];
  passage_count: number;
};

const scenarios = [
  {
    label: "Finance",
    title: "Verify a budget change",
    detail: "Find an approved amount in a workbook.",
    question: "CR-017 Approved Amount USD October 28",
    Icon: Table2,
  },
  {
    label: "Operations",
    title: "Trace an email attachment",
    detail: "Find an inspection note inside an email.",
    question: "LANTERN-905 inspection note",
    Icon: Mail,
  },
  {
    label: "Legal",
    title: "Find the current contract",
    detail: "Inspect the current supplier agreement.",
    question: "CTR-044 supplier agreement",
    Icon: FileText,
  },
];

async function request<T>(path = "", question?: string): Promise<T> {
  const response = await fetch("/v1/showcase" + path, {
    method: question === undefined ? "GET" : "POST",
    ...(question === undefined
      ? {}
      : {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question }),
        }),
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) throw response.status;
  return response.json();
}

function message(error: unknown): string {
  if (error === 429)
    return "The shared demo reached its request limit. Try again in a minute.";
  if (error === 404 || error === 403)
    return "The reviewed showcase or source is unavailable.";
  return "The live service is temporarily unavailable. Please try again.";
}

export function Showcase() {
  const [overview, setOverview] = useState<Overview>();
  const [overviewError, setOverviewError] = useState("");
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<Result>();
  const [searched, setSearched] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [previewError, setPreviewError] = useState("");
  const [previewBusy, setPreviewBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [library, setLibrary] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const previewEpoch = useRef(0);

  useEffect(() => {
    let active = true;
    request<Overview>().then(
      (value) => {
        if (active) setOverview(value);
      },
      (reason) => {
        if (active) setOverviewError(message(reason));
      },
    );
    return () => {
      active = false;
    };
  }, []);

  function choose(value: string) {
    setQuestion(value);
    setResult(undefined);
    setError("");
  }

  async function search(value: string) {
    if (!value.trim() || busy || !overview) return;
    setQuestion(value);
    setSearched(value.trim());
    setResult(undefined);
    setError("");
    setExpanded(false);
    setBusy(true);
    const started = performance.now();
    try {
      setResult(await request<Result>("/query", value.trim()));
      setElapsed(Math.round(performance.now() - started));
    } catch (reason) {
      setError(message(reason));
    } finally {
      setBusy(false);
    }
  }

  async function openSource(source: Result["sources"][number]) {
    const epoch = ++previewEpoch.current;
    setPreview(undefined);
    setPreviewError("");
    setPreviewBusy(true);
    dialog.current?.showModal();
    try {
      const value = await request<Preview>(
        "/sources/" + encodeURIComponent(source.id),
      );
      if (epoch === previewEpoch.current) setPreview(value);
    } catch (reason) {
      if (epoch === previewEpoch.current) setPreviewError(message(reason));
    } finally {
      if (epoch === previewEpoch.current) setPreviewBusy(false);
    }
  }

  return (
    <div className="public-showcase">
      <header className="showcase-top">
        <a className="showcase-brand" href="/showcase">
          <span>
            <Layers />
          </span>
          Veridex
        </a>
        <span className="showcase-divider" />
        <span className="showcase-top-label">Evidence workspace</span>
        <div className="showcase-top-end">
          <span className="showcase-live">
            <i className={overview ? "online" : ""} />
            {overview ? "Live demo" : "Demo"}
          </span>
          <a href="/" className="showcase-signin">
            Private workspace <ArrowUpRight />
          </a>
        </div>
      </header>
      <main className="showcase-main">
        <section className="showcase-intro">
          <div>
            <span className="showcase-kicker">
              <ShieldCheck /> Read-only · Synthetic data
            </span>
            <h1>
              Find the evidence.
              <br />
              <span>Verify the source.</span>
            </h1>
            <p>
              Explore a live enterprise document intelligence pipeline. Search
              approved versions of contracts, financial records, spreadsheets
              and email attachments.
            </p>
          </div>
          <aside className="showcase-snapshot" aria-label="Live corpus">
            <div>
              <Database /> <strong>Meridian / Project Horizon</strong>
            </div>
            <small>Fictional enterprise knowledge base</small>
            <div className="showcase-counts">
              <div>
                <strong>{overview?.documents.length ?? "—"}</strong>
                <span>Current documents</span>
              </div>
              <div>
                <strong>{overview?.passage_count ?? "—"}</strong>
                <span>Indexed passages</span>
              </div>
            </div>
            <span className="showcase-snapshot-foot">
              <ShieldCheck /> Version-aware, access-scoped retrieval
            </span>
          </aside>
        </section>
        {overviewError && (
          <p className="showcase-alert" role="alert">
            {overviewError}
          </p>
        )}
        <div className="showcase-layout">
          <section className="showcase-work">
            <h2>
              <Search /> Search the knowledge base
            </h2>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void search(question);
              }}
              className="showcase-search"
            >
              <label htmlFor="showcase-question">Question or keywords</label>
              <div>
                <input
                  id="showcase-question"
                  value={question}
                  maxLength={512}
                  required
                  disabled={busy}
                  placeholder="e.g. CTR-044 supplier agreement"
                  onChange={(event) => choose(event.target.value)}
                />
                <button disabled={busy || !overview || !question.trim()}>
                  {busy ? "Searching…" : "Find evidence"} <ArrowRight />
                </button>
              </div>
            </form>
            <div className="showcase-examples">
              <h3>Try a guided investigation</h3>
              {scenarios.map(
                ({ label, title, detail, question: value, Icon }) => (
                  <button
                    key={label}
                    disabled={busy || !overview}
                    className="showcase-scenario"
                    onClick={() => void search(value)}
                  >
                    <span className="showcase-scenario-icon">
                      <Icon />
                    </span>
                    <span>
                      <small>{label}</small>
                      <strong>{title}</strong>
                      <span>{detail}</span>
                    </span>
                    <ChevronRight />
                  </button>
                ),
              )}
            </div>
            <div
              className="showcase-results"
              aria-live="polite"
              aria-busy={busy}
            >
              <h3>
                <BookOpen /> Evidence sources{" "}
                {result && <span>{result.sources.length}</span>}
              </h3>
              {busy && (
                <p className="showcase-empty">
                  Searching live indexed publications…
                </p>
              )}
              {error && (
                <p className="showcase-alert" role="alert">
                  {error}
                </p>
              )}
              {!busy && !error && !result && (
                <p className="showcase-empty">
                  Run a search to inspect the matching source passages.
                </p>
              )}
              {result && (
                <>
                  <p className="showcase-result-note">
                    {result.sources.length ? (
                      <>
                        Live results for “{searched}” ·{" "}
                        {(elapsed / 1000).toFixed(1)} s<br />
                        Ranked source passages, not a generated answer.
                      </>
                    ) : (
                      "No matching evidence was returned."
                    )}
                  </p>
                  {result.sources
                    .slice(0, expanded ? undefined : 6)
                    .map((source) => (
                      <button
                        key={source.id}
                        className="showcase-citation"
                        onClick={() => void openSource(source)}
                      >
                        <FileText />
                        <span>
                          <strong>{source.title}</strong>
                          <small>{source.locator}</small>
                        </span>
                        <ArrowUpRight />
                      </button>
                    ))}
                  {result.sources.length > 6 && (
                    <button
                      className="showcase-more"
                      onClick={() => setExpanded(!expanded)}
                    >
                      {expanded
                        ? "Show fewer sources"
                        : "Show all " + result.sources.length + " sources"}
                    </button>
                  )}
                </>
              )}
            </div>
          </section>
          <aside className="showcase-side">
            <section>
              <h2>How the evidence is verified</h2>
              <ol className="showcase-pipeline">
                <li>
                  <strong>Ingest & extract</strong>
                  <span>Parse documents, tables and attachments.</span>
                </li>
                <li>
                  <strong>Publish current versions</strong>
                  <span>Validate chunks and index integrity.</span>
                </li>
                <li>
                  <strong>Retrieve & verify</strong>
                  <span>
                    Rank permitted sources and recheck authorization before
                    release.
                  </span>
                </li>
              </ol>
              <p className="showcase-note">
                This live free-tier demo uses lexical BM25 retrieval and
                evidence ranking. The separate OpenAI RAG qualification is
                documented in the repository.
              </p>
            </section>
            <section className="showcase-library">
              <h2>Document library</h2>
              <p>
                Only reviewed current synthetic publications are available here.
              </p>
              {overview && (
                <>
                  <button
                    className="showcase-more"
                    aria-expanded={library}
                    onClick={() => setLibrary(!library)}
                  >
                    {library
                      ? "Hide documents"
                      : "View " + overview.documents.length + " documents"}
                  </button>
                  {library && (
                    <ul>
                      {overview.documents.map((doc, i) => (
                        <li key={i}>
                          <FileText />
                          <span>
                            {doc.title}
                            <small>
                              Version {doc.version} · {doc.passages} passages
                            </small>
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              )}
            </section>
            <section>
              <h2>Engineering evidence</h2>
              <p>
                Architecture, security gates, evaluation and deployment
                documentation.
              </p>
              <a
                className="showcase-repository"
                href="https://github.com/NagaRamya1531-tech/Veridex"
                target="_blank"
                rel="noreferrer"
              >
                View GitHub repository <ArrowUpRight />
              </a>
            </section>
          </aside>
        </div>
      </main>
      <footer className="showcase-footer">
        <span>Veridex · Portfolio project by Naga Ramya Gurrala</span>
        <span>Fictional data · No uploads or paid inference</span>
      </footer>
      <dialog
        className="showcase-dialog"
        ref={dialog}
        aria-label="Source preview"
        onClose={() => {
          ++previewEpoch.current;
          setPreview(undefined);
          setPreviewError("");
          setPreviewBusy(false);
        }}
      >
        <div className="showcase-dialog-head">
          <span>
            <ShieldCheck /> Verified source excerpt
          </span>
          <button
            onClick={() => dialog.current?.close()}
            aria-label="Close preview"
          >
            <X />
          </button>
        </div>
        {previewBusy && <p role="status">Loading source…</p>}
        {previewError && (
          <p role="alert" className="showcase-alert">
            {previewError}
          </p>
        )}
        {preview && (
          <>
            <h2>{preview.title}</h2>
            <p>{preview.locator}</p>
            <pre>{preview.text}</pre>
          </>
        )}
      </dialog>
    </div>
  );
}
