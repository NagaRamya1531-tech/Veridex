import { appendSample, type Sample } from "./monitor";
import { Notebook, useNotebook } from "./notebook";
import { subject, expand } from "./follow-up";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FileText,
  GitBranch,
  Gauge,
  Layers,
  Mail,
  Menu,
  Search,
  ShieldCheck,
  Sparkles,
  Table2,
  X,
} from "lucide-react";
import { type Preview, type Result } from "./api";
import "./showcase.css";
import { Folio } from "./folio";
import { Quality, type LiveTrace } from "./quality";
import { EvidenceReader } from "./evidence-reader";
import { displayTitle } from "./evidence-model";

type Overview = {
  documents: { title: string; version: number; passages: number }[];
  passage_count: number;
  ai_available?: boolean;
};

type Source = Result["sources"][number];
type Mode = "answer" | "query" | "generate";
type ShowcaseResult = Result & {
  method?: "model" | "extractive" | "unavailable";
  reason?: string;
  claims?: { source_id: string; focus: string; support: string }[];
};

const aiNotices: Record<string, string> = {
  quota:
    "The shared free-model allowance is temporarily exhausted. Use exact answers or evidence search.",
  provider_unavailable:
    "The model is temporarily unavailable. Exact answers and evidence search are still available.",
  invalid_response:
    "The model response failed source validation and was withheld.",
  question_rejected:
    "This question cannot be sent to the external model. Use only fictional project questions without personal details, links or credentials.",
  context_limit:
    "The complete reviewed evidence exceeds the model's bounded context. Use evidence search.",
  missing_reference:
    "The requested record identifier was not found in reviewed current evidence.",
};

const scenarios = [
  {
    label: "Finance",
    title: "Verify a budget change",
    detail: "Trace an approved amount in a workbook.",
    question: "What is the approved amount for CR-017?",
    Icon: Table2,
  },
  {
    label: "Operations",
    title: "Trace an email attachment",
    detail: "Inspect a note attached to an email.",
    question: "When is LANTERN-905 inspection scheduled?",
    Icon: Mail,
  },
  {
    label: "Legal",
    title: "Find the current contract ceiling",
    detail: "Review the latest supplier agreement.",
    question: "What is the contract ceiling for CTR-044?",
    Icon: FileText,
  },
];

const compactQuery = "(max-width: 1099px)";

async function request<T>(
  path = "",
  question?: string,
  observe?: (response: Response) => void,
  hybrid = false,
): Promise<T> {
  const response = await fetch("/v1/showcase" + path, {
    method: question === undefined ? "GET" : "POST",
    ...(question === undefined
      ? {}
      : {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            path === "/generate"
              ? { question, synthetic_only: true }
              : path === "/query" && hybrid
                ? { question, ranking: "hybrid" }
                : { question },
          ),
        }),
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    signal: AbortSignal.timeout(30000),
  });
  observe?.(response);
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

function useViewport(query: string) {
  const [compact, setCompact] = useState(
    () => window.matchMedia(query).matches,
  );
  useEffect(() => {
    const media = window.matchMedia(query);
    const change = () => setCompact(media.matches);
    media.addEventListener("change", change);
    change();
    return () => media.removeEventListener("change", change);
  }, [query]);
  return compact;
}

function SourceIcon({ source }: { source: Source }) {
  const text = (source.title + " " + source.locator).toLowerCase();
  const Icon = /email|mime/.test(text)
    ? Mail
    : /sheet|workbook|budget|ledger/.test(text)
      ? Table2
      : FileText;
  return <Icon aria-hidden="true" />;
}

export function Showcase() {
  const book = useNotebook();
  const [overview, setOverview] = useState<Overview>();
  const [overviewError, setOverviewError] = useState("");
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [overviewAttempt, setOverviewAttempt] = useState(0);
  const [question, setQuestion] = useState("");
  const [hybrid, setHybrid] = useState(false);
  const [mode, setMode] = useState<Mode>("answer");
  const [searchedMode, setSearchedMode] = useState<Mode>("answer");
  const [result, setResult] = useState<ShowcaseResult>();
  const [consent, setConsent] = useState(false);
  const [searched, setSearched] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Source>();
  const [preview, setPreview] = useState<Preview>();
  const [previewError, setPreviewError] = useState("");
  const [previewBusy, setPreviewBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [library, setLibrary] = useState(false);
  const [libraryFilter, setLibraryFilter] = useState("");
  const [navOpen, setNavOpen] = useState(false);
  const [engineering, setEngineering] = useState(false);
  const [qualityMode, setQualityMode] = useState(false);
  const [samples, setSamples] = useState<Sample[]>([]);
  function recordTrace(trace: LiveTrace & { quota?: boolean }) {
    setLiveTrace(trace);
    setSamples((old) => appendSample(old, trace));
  }
  const [liveTrace, setLiveTrace] = useState<LiveTrace>();
  const compact = useViewport(compactQuery);
  const mobile = useViewport("(max-width: 760px)");
  const dialog = useRef<HTMLDialogElement>(null);
  const previewEpoch = useRef(0);
  // Synchronous admission avoids duplicate form/citation requests before React paints.
  const inFlight = useRef(false);
  const questionInput = useRef<HTMLInputElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const closeMenuButton = useRef<HTMLButtonElement>(null);
  const navigationWasOpen = useRef(false);

  useEffect(() => {
    let active = true;
    request<Overview>().then(
      (value) => {
        if (active) {
          setOverview(value);
          setOverviewLoading(false);
        }
      },
      (reason) => {
        if (active) {
          setOverviewError(message(reason));
          setOverviewLoading(false);
        }
      },
    );
    return () => {
      active = false;
    };
  }, [overviewAttempt]);

  useEffect(() => {
    const element = dialog.current;
    if (compact && selected && element && !element.open) element.showModal();
  }, [compact, selected]);

  useEffect(() => {
    if (!mobile) {
      setNavOpen(false);
      navigationWasOpen.current = false;
      return;
    }
    if (!navOpen) {
      if (navigationWasOpen.current) menuButton.current?.focus();
      navigationWasOpen.current = false;
      return;
    }
    navigationWasOpen.current = true;
    closeMenuButton.current?.focus();
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setNavOpen(false);
      if (event.key === "Tab") {
        const nav = closeMenuButton.current?.closest("aside");
        const focusable = nav?.querySelectorAll<HTMLElement>(
          "a[href],button:not([disabled]),input:not([disabled])",
        );
        if (!focusable?.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [mobile, navOpen]);

  function resetPreview() {
    ++previewEpoch.current;
    setSelected(undefined);
    setPreview(undefined);
    setPreviewError("");
  }

  function closePreview() {
    if (dialog.current?.open) dialog.current.close();
    resetPreview();
  }

  function choose(value: string) {
    setQuestion(value);
  }

  async function search(value: string, requestedMode: Mode = mode) {
    if (
      !value.trim() ||
      inFlight.current ||
      !overview ||
      value.length > 512 ||
      (requestedMode === "generate" && (!overview.ai_available || !consent))
    )
      return;
    inFlight.current = true;
    closePreview();
    setQuestion(value);
    setSearched(value.trim());
    setQualityMode(false);
    setMode(requestedMode);
    setConsent(false);
    setSearchedMode(requestedMode);
    setResult(undefined);
    setError("");
    setExpanded(false);
    setBusy(true);
    setNavOpen(false);
    const started = performance.now();
    let http: number | null = null;
    let trace: string | null = null;
    setLiveTrace(undefined);
    try {
      const reply = await request<ShowcaseResult>(
        "/" + requestedMode,
        value.trim(),
        (response) => {
          http = response.status;
          const id = response.headers.get("x-trace-id");
          trace =
            id &&
            /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
              id,
            )
              ? id
              : null;
        },
        hybrid,
      );
      const duration = Math.round(performance.now() - started);
      setClearSubject(false);
      setResult(reply);
      book.record(value.trim(), requestedMode, reply.status);
      setElapsed(duration);
      recordTrace({
        trace,
        http,
        elapsed: duration,
        mode: requestedMode,
        status: reply.status,
        quota: reply.reason === "quota",
        method:
          reply.method ??
          (requestedMode === "query" ? "retrieval" : "extractive"),
        citations: reply.sources.length,
      });
    } catch (reason) {
      setError(message(reason));
      recordTrace({
        trace,
        http,
        elapsed: Math.round(performance.now() - started),
        mode: requestedMode,
        status: "request_failed",
        method: "unavailable",
        citations: null,
      });
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  async function openSource(source: Source) {
    if (inFlight.current) return;
    inFlight.current = true;
    const epoch = ++previewEpoch.current;
    setSelected(source);
    setPreview(undefined);
    setPreviewError("");
    setPreviewBusy(true);
    try {
      const value = await request<Preview>(
        "/sources/" + encodeURIComponent(source.id),
      );
      if (epoch === previewEpoch.current) setPreview(value);
    } catch (reason) {
      if (epoch === previewEpoch.current) setPreviewError(message(reason));
    } finally {
      inFlight.current = false;
      setPreviewBusy(false);
    }
  }

  function retryOverview() {
    if (overviewLoading) return;
    setOverviewError("");
    setOverviewLoading(true);
    setOverviewAttempt((attempt) => attempt + 1);
  }

  const [clearSubject, setClearSubject] = useState(false);
  const topic =
    !clearSubject &&
    mode === "answer" &&
    searchedMode === "answer" &&
    result?.status === "answered" &&
    result.sources.length
      ? subject(result.text)
      : undefined;
  const expandedQuestion = expand(topic, question);
  const disabled = busy || previewBusy || !overview;
  const documents = overview?.documents.filter((doc) =>
    (doc.title + " " + displayTitle(doc.title))
      .toLowerCase()
      .includes(libraryFilter.trim().toLowerCase()),
  );

  function switchMode(next: Mode) {
    if (inFlight.current) return;
    closePreview();
    setMode(next);
    if (next !== "generate") setConsent(false);
    setSearched("");
    setResult(undefined);
    setError("");
    questionInput.current?.focus();
  }

  function prepareResearch() {
    if (inFlight.current || !overview?.ai_available) return;
    setConsent(false);
    setQuestion(searched);
    switchMode("generate");
    questionInput.current?.scrollIntoView({ block: "center" });
  }

  function investigations() {
    return (
      <section className="showcase-examples" aria-label="Guided investigations">
        <h2>Explore Project Horizon</h2>
        <div className="showcase-scenarios">
          {scenarios.map(({ label, title, detail, question: value, Icon }) => (
            <button
              key={label}
              type="button"
              disabled={disabled}
              className="showcase-scenario"
              onClick={() => void search(value, "answer")}
            >
              <div className="showcase-scenario-top">
                <span className="showcase-scenario-icon">
                  <Icon aria-hidden="true" />
                </span>
                <ArrowUpRight aria-hidden="true" />
              </div>
              <small>{label}</small>
              <strong>{title}</strong>
              <span>{detail}</span>
            </button>
          ))}
        </div>
      </section>
    );
  }

  function inspector() {
    return (
      <>
        <div className="showcase-dialog-head">
          <div className="showcase-inspector-label">
            <BookOpen aria-hidden="true" />
            <span>Source inspector</span>
          </div>
          {selected && (
            <button
              type="button"
              className="showcase-icon-button"
              onClick={closePreview}
              aria-label="Close preview"
            >
              <X aria-hidden="true" />
            </button>
          )}
        </div>
        {!selected && (
          <div className="showcase-inspector-empty">
            <Folio />
            <h3>From answer to source</h3>
            <p>
              Open a citation to see the original passage, its location and the
              approved version.
            </p>
            {overview && !compact && (
              <section className="folio-files" aria-label="Search by title">
                <h4>Search by title</h4>
                {overview.documents.slice(0, 3).map((doc, i) => (
                  <button
                    key={i}
                    type="button"
                    disabled={disabled}
                    onClick={() => void search(doc.title, "query")}
                    title={displayTitle(doc.title)}
                  >
                    <FileText aria-hidden="true" />
                    <span>{displayTitle(doc.title)}</span>
                    <small>v{doc.version}</small>
                    <ArrowUpRight aria-hidden="true" />
                  </button>
                ))}
              </section>
            )}
          </div>
        )}
        {selected && (
          <div className="showcase-inspector-body">
            <span className="showcase-source-chip">
              <SourceIcon source={selected} /> Source passage
            </span>
            <h3 title={preview?.title ?? selected.title}>
              {displayTitle(preview?.title ?? selected.title)}
            </h3>
            <p className="showcase-locator">
              {preview?.locator ?? selected.locator}
            </p>
            {previewBusy && (
              <div className="showcase-loading" role="status">
                <span className="showcase-spinner" /> Loading source…
              </div>
            )}
            {previewError && (
              <div className="showcase-alert" role="alert">
                {previewError}
                <button
                  type="button"
                  className="showcase-subtle-button"
                  onClick={() => void openSource(selected)}
                >
                  Retry source <ArrowRight aria-hidden="true" />
                </button>
              </div>
            )}
            {preview && (
              <>
                <div className="showcase-verified">
                  <CheckCircle2 aria-hidden="true" /> Verified current source
                </div>
                <EvidenceReader
                  key={selected.id}
                  preview={preview}
                  question={searched}
                  answer={result?.status === "answered" ? result.text : ""}
                />
                <p className="showcase-inspector-note">
                  Authorized source excerpt · Original text preserved
                </p>
              </>
            )}
          </div>
        )}
      </>
    );
  }

  return (
    <div className="public-showcase">
      <div className="showcase-app">
        <aside
          className={"showcase-sidebar" + (navOpen ? " is-open" : "")}
          aria-label="Workspace navigation"
          role={mobile && navOpen ? "dialog" : undefined}
          aria-modal={mobile && navOpen ? true : undefined}
        >
          <div className="showcase-sidebar-header">
            <a className="showcase-brand" href="/showcase">
              <span className="showcase-brand-symbol">
                <Layers aria-hidden="true" />
              </span>
              <span>
                veridex<span className="showcase-brand-dot">.</span>
              </span>
            </a>
            <button
              className="showcase-icon-button showcase-mobile-close"
              type="button"
              ref={closeMenuButton}
              aria-label="Close navigation"
              onClick={() => setNavOpen(false)}
            >
              <X aria-hidden="true" />
            </button>
          </div>

          <div className="showcase-corpus" aria-label="Live corpus">
            <div className="showcase-corpus-icon">
              <Database aria-hidden="true" />
            </div>
            <div>
              <strong>Project Horizon</strong>
              <small>Meridian · Synthetic</small>
            </div>
          </div>

          <nav className="showcase-nav" aria-label="Workspace">
            <button
              className={
                "showcase-nav-item" + (!qualityMode ? " is-active" : "")
              }
              type="button"
              aria-current={!qualityMode ? "page" : undefined}
              onClick={() => {
                setQualityMode(false);
                setNavOpen(false);
                questionInput.current?.focus();
              }}
            >
              <Search aria-hidden="true" /> Ask Veridex
              <ChevronRight aria-hidden="true" />
            </button>
            <button
              type="button"
              className={
                "showcase-nav-item" + (qualityMode ? " is-active" : "")
              }
              aria-current={qualityMode ? "page" : undefined}
              disabled={busy || previewBusy}
              onClick={() => {
                closePreview();
                setQualityMode(true);
                setNavOpen(false);
              }}
            >
              <Gauge aria-hidden="true" /> Quality & traces
              <ChevronRight aria-hidden="true" />
            </button>
            <div className="showcase-library">
              <button
                type="button"
                className="showcase-nav-item"
                aria-expanded={library}
                onClick={() => setLibrary(!library)}
                disabled={!overview}
              >
                <BookOpen aria-hidden="true" /> Document library{" "}
                <span className="showcase-nav-count">
                  {overview?.documents.length ?? "–"}
                </span>
                <span className="showcase-sr-only">
                  {library
                    ? "Hide documents"
                    : "View " +
                      (overview?.documents.length ?? 0) +
                      " documents"}
                </span>
                <ChevronDown
                  className={library ? "is-rotated" : ""}
                  aria-hidden="true"
                />
              </button>
              {library && overview && (
                <div className="showcase-library-content">
                  <label
                    className="showcase-sr-only"
                    htmlFor="showcase-library-filter"
                  >
                    Filter documents
                  </label>
                  <input
                    id="showcase-library-filter"
                    placeholder="Filter documents…"
                    value={libraryFilter}
                    onChange={(event) => setLibraryFilter(event.target.value)}
                  />
                  <ul>
                    {documents?.map((doc, i) => (
                      <li key={doc.title + doc.version + i}>
                        <button
                          type="button"
                          disabled={disabled}
                          onClick={() => void search(doc.title, "query")}
                        >
                          <FileText aria-hidden="true" />
                          <span>
                            <strong title={displayTitle(doc.title)}>
                              {displayTitle(doc.title)}
                            </strong>
                            <small>
                              Version {doc.version} · {doc.passages} passages
                            </small>
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                  {!documents?.length && (
                    <p className="showcase-library-empty">
                      No matching documents.
                    </p>
                  )}
                </div>
              )}
            </div>
            <button
              className="showcase-nav-item"
              type="button"
              aria-expanded={engineering}
              onClick={() => setEngineering(!engineering)}
            >
              <ShieldCheck aria-hidden="true" /> How it works
              <ChevronDown
                className={engineering ? "is-rotated" : ""}
                aria-hidden="true"
              />
            </button>
            {engineering && (
              <div className="showcase-engineering">
                <p>
                  Parse and normalize documents, publish verified versions, rank
                  authorized passages, then recheck source access.
                </p>
                <a
                  href="https://github.com/NagaRamya1531-tech/Veridex/blob/main/docs/PORTFOLIO_CASE_STUDY.md"
                  target="_blank"
                  rel="noreferrer"
                >
                  Engineering case study <ArrowUpRight aria-hidden="true" />
                </a>
              </div>
            )}
          </nav>

          <div className="showcase-sidebar-bottom">
            <div
              className="showcase-counts"
              aria-label="Indexed corpus metrics"
            >
              <div>
                <strong>{overview?.documents.length ?? "—"}</strong>
                <span>
                  {overview?.documents.length === 1 ? "Document" : "Documents"}
                </span>
              </div>
              <div>
                <strong>{overview?.passage_count ?? "—"}</strong>
                <span>
                  {overview?.passage_count === 1 ? "Passage" : "Passages"}
                </span>
              </div>
            </div>
            <div className="showcase-scope">
              <ShieldCheck aria-hidden="true" />
              <span>Read-only · Reviewed current versions</span>
            </div>
            <a
              className="showcase-nav-item"
              href="https://github.com/NagaRamya1531-tech/Veridex"
              target="_blank"
              rel="noreferrer"
            >
              <GitBranch aria-hidden="true" /> GitHub repository
              <ArrowUpRight aria-hidden="true" />
            </a>
            <div className="showcase-credit">Built by Naga Ramya Gurrala</div>
          </div>
        </aside>
        {navOpen && (
          <button
            type="button"
            className="showcase-nav-overlay"
            aria-label="Dismiss navigation"
            tabIndex={-1}
            onClick={() => setNavOpen(false)}
          />
        )}

        <div className="showcase-main" inert={mobile && navOpen}>
          <header className="showcase-top">
            <div className="showcase-breadcrumb">
              <button
                type="button"
                className="showcase-icon-button showcase-menu"
                ref={menuButton}
                aria-label="Open navigation"
                aria-expanded={navOpen}
                onClick={() => setNavOpen(true)}
              >
                <Menu aria-hidden="true" />
              </button>
              <span className="showcase-breadcrumb-product">Workspace</span>
              <ChevronRight aria-hidden="true" />
              <strong>
                {qualityMode
                  ? "Quality & traces"
                  : mode === "generate"
                    ? "AI research"
                    : mode === "answer"
                      ? "Ask Veridex"
                      : "Evidence search"}
              </strong>
              <span className="showcase-mobile-brand">
                veridex<span>.</span>
              </span>
            </div>
            <div className="showcase-top-end">
              <span className="showcase-live">
                <i className={overview ? "online" : ""} />
                {overview
                  ? "Live demo"
                  : overviewLoading
                    ? "Connecting"
                    : "Offline"}
              </span>
              <a href="/" className="showcase-signin">
                Private <span>workspace</span>{" "}
                <ArrowUpRight aria-hidden="true" />
              </a>
            </div>
          </header>

          {qualityMode && (
            <Quality
              samples={samples}
              reset={() => {
                setSamples([]);
                setLiveTrace(undefined);
              }}
              trace={liveTrace}
              back={() => setQualityMode(false)}
            />
          )}
          <main className="showcase-content" hidden={qualityMode}>
            <div className="showcase-work">
              <div className="showcase-intro">
                <p className="showcase-eyebrow">
                  <Database aria-hidden="true" /> MERIDIAN / PROJECT HORIZON
                </p>
                <h1>
                  Ask your documents.
                  <br />
                  <span>Verify every answer.</span>
                </h1>
                <p className="showcase-description">
                  Check a contract, trace a budget change or find an email. Open
                  any citation to read the source.
                </p>
                {overview && (
                  <p className="showcase-mobile-metrics">
                    {overview.documents.length}{" "}
                    {overview.documents.length === 1 ? "document" : "documents"}{" "}
                    · {overview.passage_count} searchable passages
                  </p>
                )}
              </div>

              <div
                className="showcase-modes"
                role="group"
                aria-label="Query mode"
              >
                <button
                  type="button"
                  disabled={busy || previewBusy}
                  aria-pressed={mode === "answer"}
                  onClick={() => switchMode("answer")}
                >
                  Ask a question
                </button>
                <button
                  type="button"
                  disabled={busy || previewBusy}
                  aria-pressed={mode === "query"}
                  onClick={() => switchMode("query")}
                >
                  Search evidence
                </button>
                {overview?.ai_available && (
                  <button
                    type="button"
                    disabled={busy || previewBusy}
                    aria-pressed={mode === "generate"}
                    onClick={() => switchMode("generate")}
                  >
                    <Sparkles aria-hidden="true" /> AI research
                  </button>
                )}
              </div>
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  void search(expandedQuestion ?? question);
                }}
                className="showcase-search"
              >
                {topic && (
                  <div className="follow-up">
                    <span aria-live="polite">
                      {expandedQuestion
                        ? "Will ask “" + expandedQuestion + "”"
                        : "Following up on " + topic}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setClearSubject(true);
                        questionInput.current?.focus();
                      }}
                    >
                      Clear context
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        choose(
                          topic.startsWith("PRJ-")
                            ? "What if we spend another $500,000?"
                            : topic.startsWith("CTR-")
                              ? "What notice does it require?"
                              : "When was it approved?",
                        );
                        questionInput.current?.focus();
                      }}
                    >
                      Try a follow-up
                    </button>
                  </div>
                )}
                <label htmlFor="showcase-question">Question or keywords</label>
                <div className="showcase-search-box">
                  <Search aria-hidden="true" />
                  <input
                    id="showcase-question"
                    ref={questionInput}
                    value={question}
                    maxLength={512}
                    required
                    disabled={busy}
                    placeholder="Ask a question about Project Horizon…"
                    onChange={(event) => choose(event.target.value)}
                  />
                  <button
                    type="submit"
                    disabled={
                      disabled ||
                      !question.trim() ||
                      (mode === "generate" && !consent)
                    }
                  >
                    {busy
                      ? "Working…"
                      : mode === "generate"
                        ? "Ask AI"
                        : mode === "answer"
                          ? "Ask Veridex"
                          : "Find evidence"}{" "}
                    <ArrowRight aria-hidden="true" />
                  </button>
                </div>
                <div className="showcase-search-meta">
                  <span>
                    <ShieldCheck aria-hidden="true" /> Access-scoped retrieval
                  </span>
                  <span>
                    {mode === "generate"
                      ? "Groq · Bounded evidence selection"
                      : mode === "answer"
                        ? "Exact answers · No LLM calls"
                        : hybrid
                          ? "Hybrid · Ranked passages"
                          : "BM25 · Ranked passages"}
                  </span>
                </div>
                {mode === "query" && (
                  <div className="showcase-ai-settings">
                    <label className="showcase-consent">
                      <input
                        type="checkbox"
                        checked={hybrid}
                        disabled={disabled}
                        onChange={(e) => {
                          setHybrid(e.target.checked);
                          switchMode("query");
                        }}
                      />
                      Try hybrid search · combine keywords and semantic
                      similarity
                    </label>
                  </div>
                )}
                {mode === "generate" && (
                  <div className="showcase-ai-settings">
                    <label className="showcase-consent">
                      <input
                        type="checkbox"
                        checked={consent}
                        disabled={busy}
                        onChange={(event) => setConsent(event.target.checked)}
                      />
                      <span>
                        I will ask only about this fictional corpus. My question
                        and reviewed evidence may be sent to Groq. Do not enter
                        personal or confidential data.
                      </span>
                    </label>
                    <button
                      type="button"
                      className="showcase-ai-example"
                      disabled={busy || previewBusy}
                      onClick={() => {
                        choose(
                          "What termination notice does the latest supplier agreement require?",
                        );
                        questionInput.current?.focus();
                      }}
                    >
                      Try: supplier termination notice{" "}
                      <ArrowRight aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      className="showcase-ai-example"
                      disabled={busy || previewBusy}
                      onClick={() => {
                        choose(
                          "What termination notice does the latest supplier agreement require, and when is the ventilation inspection scheduled?",
                        );
                        questionInput.current?.focus();
                      }}
                    >
                      Compare notice and inspection dates{" "}
                      <ArrowRight aria-hidden="true" />
                    </button>
                  </div>
                )}
              </form>

              <Notebook
                book={book}
                disabled={disabled}
                restore={(value, next) => {
                  if (inFlight.current) return;
                  setQuestion(value);
                  setConsent(false);
                  setLiveTrace(undefined);
                  setClearSubject(true);
                  switchMode(next);
                  questionInput.current?.scrollIntoView({ block: "center" });
                }}
              />
              {overviewError && (
                <div className="showcase-alert" role="alert">
                  {overviewError}
                  <button
                    type="button"
                    className="showcase-subtle-button"
                    onClick={retryOverview}
                  >
                    Reconnect <ArrowRight aria-hidden="true" />
                  </button>
                </div>
              )}

              {!searched && investigations()}

              {result &&
                overview?.ai_available &&
                (searchedMode === "query" ||
                  (searchedMode === "answer" &&
                    result.status === "insufficient")) && (
                  <aside
                    className="research-handoff"
                    aria-label="Research options"
                  >
                    <Sparkles aria-hidden="true" />
                    <div>
                      <strong>
                        {searchedMode === "answer"
                          ? "No exact match"
                          : "Ask about these documents"}
                      </strong>
                      <p>
                        Review this question before sending it to Groq with
                        evidence from the fictional library.
                      </p>
                      <q>{searched}</q>
                    </div>
                    <button
                      type="button"
                      className="showcase-subtle-button"
                      disabled={disabled || question.trim() !== searched}
                      onClick={prepareResearch}
                    >
                      Review for AI research <ArrowRight aria-hidden="true" />
                    </button>
                  </aside>
                )}

              {result && searchedMode !== "query" && (
                <section
                  className={
                    "showcase-answer " +
                    (result.status === "answered" ? "is-answered" : "")
                  }
                  aria-label="Answer"
                  aria-live="polite"
                >
                  <div className="showcase-answer-heading">
                    {result.status === "answered" ? (
                      <CheckCircle2 aria-hidden="true" />
                    ) : (
                      <ShieldCheck aria-hidden="true" />
                    )}
                    <h2>
                      {result.status === "answered"
                        ? result.method === "model"
                          ? "AI-selected answer"
                          : "Verified answer"
                        : result.status === "conflict"
                          ? "Conflicting evidence"
                          : "Insufficient evidence"}
                    </h2>
                    <span>{(elapsed / 1000).toFixed(1)} s</span>
                  </div>
                  {result.method === "model" && result.claims?.length ? (
                    <ol className="showcase-claims">
                      {result.claims.map((claim, i) => {
                        const source = result.sources.find(
                          (s) => s.id === claim.source_id,
                        );
                        return (
                          <li key={claim.source_id}>
                            <p>
                              {claim.support.split("\n").map((line, j) => (
                                <span key={j}>
                                  {line === claim.focus ? (
                                    <strong>{line}</strong>
                                  ) : (
                                    line
                                  )}
                                </span>
                              ))}
                            </p>
                            {source && (
                              <button
                                type="button"
                                className="showcase-subtle-button"
                                disabled={previewBusy}
                                onClick={() => void openSource(source)}
                              >
                                Verify claim {i + 1} ·{" "}
                                {displayTitle(source.title)}
                              </button>
                            )}
                          </li>
                        );
                      })}
                    </ol>
                  ) : (
                    <p>{result.text || "No supported answer was found."}</p>
                  )}
                  {result.status === "answered" && (
                    <small>
                      {result.method === "model"
                        ? "Groq selected the exact source excerpts. The application verified their line ranges and current access; check relevance in the citations."
                        : "Extracted or calculated from the cited current source. No language model was called."}
                    </small>
                  )}
                  {result.method === "model" &&
                    result.status !== "answered" && (
                      <small>
                        Groq evaluated the reviewed source passages. No
                        unsupported model text was released.
                      </small>
                    )}
                  {result.method === "unavailable" && (
                    <small role="status">
                      {aiNotices[result.reason ?? ""] ??
                        "AI evidence selection was withheld."}
                    </small>
                  )}
                  {result.status === "insufficient" && (
                    <>
                      <small>
                        Try a supported finance, legal or inspection question
                        with its record ID, or search the reviewed passages.
                      </small>
                      <button
                        type="button"
                        className="showcase-subtle-button"
                        disabled={disabled}
                        onClick={() => void search(searched, "query")}
                      >
                        Search related evidence{" "}
                        <ArrowRight aria-hidden="true" />
                      </button>
                    </>
                  )}
                </section>
              )}
              <section
                className="showcase-results"
                aria-live="polite"
                aria-busy={busy}
              >
                <div className="showcase-results-heading">
                  <h2>
                    {searchedMode !== "query" && result
                      ? "Cited sources"
                      : "Evidence sources"}{" "}
                    {result && <span>{result.sources.length}</span>}
                  </h2>
                  {result && (
                    <span className="showcase-latency">
                      {(elapsed / 1000).toFixed(1)} s
                    </span>
                  )}
                </div>
                {busy && (
                  <div className="showcase-loading" role="status">
                    <span className="showcase-spinner" />
                    Searching live indexed publications…
                  </div>
                )}
                {error && (
                  <div className="showcase-alert" role="alert">
                    {error}
                    <button
                      type="button"
                      className="showcase-subtle-button"
                      disabled={disabled}
                      onClick={() => void search(searched, searchedMode)}
                    >
                      {searchedMode !== "query"
                        ? "Retry question"
                        : "Retry search"}{" "}
                      <ArrowRight aria-hidden="true" />
                    </button>
                  </div>
                )}
                {!busy && !error && !result && (
                  <div className="showcase-empty">
                    <div className="showcase-empty-icon">
                      <Search aria-hidden="true" />
                    </div>
                    <div>
                      <strong>Start with a question</strong>
                      <p>
                        The approved answer and source passages will appear
                        here.
                      </p>
                    </div>
                  </div>
                )}
                {result && (
                  <>
                    <p className="showcase-result-note">
                      {result.sources.length ? (
                        <>
                          {searchedMode !== "query"
                            ? "Supporting sources for"
                            : "Live results for"}{" "}
                          “{searched}” ·{" "}
                          {searchedMode !== "query"
                            ? "Open a citation to verify the excerpt."
                            : "Ranked source passages, not a generated answer."}
                        </>
                      ) : (
                        "No matching evidence was returned."
                      )}
                    </p>
                    <div className="showcase-citations">
                      {result.sources
                        .slice(0, expanded ? undefined : 6)
                        .map((source, index) => (
                          <button
                            key={source.id}
                            type="button"
                            className={
                              "showcase-citation" +
                              (selected?.id === source.id ? " is-selected" : "")
                            }
                            disabled={previewBusy}
                            aria-pressed={selected?.id === source.id}
                            onClick={() => void openSource(source)}
                          >
                            <span
                              className="showcase-result-icon"
                              aria-hidden="true"
                            >
                              {searchedMode !== "query" ? (
                                index + 1
                              ) : (
                                <SourceIcon source={source} />
                              )}
                            </span>
                            <span className="showcase-citation-text">
                              <strong title={source.title}>
                                {displayTitle(source.title)}
                              </strong>
                              <small>{source.locator}</small>
                            </span>
                            <ChevronRight aria-hidden="true" />
                          </button>
                        ))}
                    </div>
                    {result.sources.length > 6 && (
                      <button
                        type="button"
                        className="showcase-more"
                        aria-expanded={expanded}
                        onClick={() => setExpanded(!expanded)}
                      >
                        {expanded
                          ? "Show fewer sources"
                          : "Show all " + result.sources.length + " sources"}
                        <ChevronDown
                          className={expanded ? "is-rotated" : ""}
                          aria-hidden="true"
                        />
                      </button>
                    )}
                  </>
                )}
              </section>
              {searched && investigations()}
              <footer className="showcase-footer">
                Fictional data · Read-only public workspace ·{" "}
                {overview?.ai_available
                  ? "Free-tier AI when enabled"
                  : "No paid inference"}
              </footer>
            </div>
            {!compact && (
              <aside
                className="showcase-inspector"
                aria-label="Source preview"
                aria-live="polite"
              >
                {inspector()}
              </aside>
            )}
          </main>
        </div>
      </div>
      {compact && (
        <dialog
          className="showcase-dialog"
          ref={dialog}
          aria-label="Source preview"
          onCancel={(event) => {
            event.preventDefault();
            closePreview();
          }}
        >
          {inspector()}
        </dialog>
      )}
    </div>
  );
}
