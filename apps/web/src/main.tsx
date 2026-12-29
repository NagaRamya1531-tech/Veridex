import { CompareVersions, VersionSearch } from "./archive";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Search,
  MessagesSquare,
  BookOpen,
  FileText,
  ArrowRight,
  ArrowUpRight,
  Layers,
  RefreshCw,
  LogOut,
  Upload,
  X,
  ShieldCheck,
  CheckCircle2,
  ChevronRight,
  Info,
} from "lucide-react";
import {
  request,
  upload,
  failure,
  browserAuth,
  signInEmail,
  type BrowserAuth,
  type Preview,
  type Workspace,
  type Result,
  type RecordInfo,
} from "./api";
import "./styles.css";
import { Demo, Panel, pages, prompts } from "./demo";
import { Showcase } from "./showcase";
import { EvidenceReader } from "./evidence-reader";

type Session = { token: string; workspace: Workspace; hosted?: boolean };
type Mode = "search" | "chat";

function Brand() {
  return (
    <strong className="brand">
      <Layers /> Veridex
    </strong>
  );
}

function App() {
  const [session, setSession] = useState<Session>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const current = useRef<Session | undefined>(undefined);
  const [auth, setAuth] = useState<BrowserAuth>();
  const [loginMode, setLoginMode] = useState<"email" | "token">("token");
  useEffect(() => {
    const controller = new AbortController();
    void browserAuth(controller.signal)
      .then((config) => {
        if (config && !controller.signal.aborted) {
          setAuth(config);
          setLoginMode("email");
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);
  if (session)
    return (
      <Desk
        session={session}
        exit={(reason = "") => {
          if (current.current !== session) return;
          current.current = undefined;
          setSession(undefined);
          setError(reason);
        }}
      />
    );
  return (
    <main className="login">
      <div>
        <Brand />
        <h1>Document workspace</h1>
        <p>Sign in to search verified sources and track revisions.</p>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const data = new FormData(form);
            setBusy(true);
            setError("");
            try {
              const token =
                auth && loginMode === "email"
                  ? await signInEmail(
                      auth,
                      String(data.get("email")).trim(),
                      String(data.get("password")),
                    )
                  : String(data.get("token")).trim();
              const workspace = await request<Workspace>(token, "workspace");
              current.current = { token, workspace, hosted: Boolean(auth) };
              setSession(current.current);
            } catch (status) {
              setError(failure(Number(status)));
            } finally {
              form.reset();
              setBusy(false);
            }
          }}
        >
          {auth && (
            <div className="login-options" aria-label="Sign-in method">
              <button
                type="button"
                className="plain"
                aria-pressed={loginMode === "email"}
                disabled={busy}
                onClick={() => {
                  setLoginMode("email");
                  setError("");
                }}
              >
                Email and password
              </button>
              <button
                type="button"
                className="plain"
                aria-pressed={loginMode === "token"}
                disabled={busy}
                onClick={() => {
                  setLoginMode("token");
                  setError("");
                }}
              >
                Access token
              </button>
            </div>
          )}
          {auth && loginMode === "email" ? (
            <>
              <label>
                Email
                <input
                  name="email"
                  type="email"
                  autoComplete="username"
                  required
                  maxLength={254}
                  disabled={busy}
                />
              </label>
              <label>
                Password
                <input
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  maxLength={1024}
                  disabled={busy}
                />
              </label>
            </>
          ) : (
            <label>
              Access token
              <input
                name="token"
                type="password"
                required
                autoComplete="off"
                maxLength={8192}
              />
            </label>
          )}
          {error && <p role="alert">{error}</p>}
          <button disabled={busy}>
            Sign in <ArrowRight />
          </button>
        </form>
        <small>
          <ShieldCheck />{" "}
          {auth && loginMode === "email"
            ? "Credentials go directly to Supabase. Your access token stays in memory until sign out or reload."
            : "Your token stays in memory until sign out or reload."}
        </small>
        <a className="showcase-login-link" href="/showcase">
          Explore the public evidence demo <ArrowRight />
        </a>
      </div>
    </main>
  );
}

function Desk({
  page = -1,
  go = () => {},
  session,
  exit,
}: {
  page?: number;
  go?: (i: number) => void;
  session: Session;
  exit: (reason?: string) => void;
}) {
  const { token } = session;
  const [workspace, setWorkspace] = useState(session.workspace);
  const [selected, setSelected] = useState(
    session.workspace.corpora[0]?.id ?? "",
  );
  const corpus =
    workspace.corpora.find((c) => c.id === selected) ?? workspace.corpora[0];
  const docs = workspace.documents.filter((d) => d.corpus_id === corpus?.id);
  const [documentFilter, setDocumentFilter] = useState("");
  const [pendingOnly, setPendingOnly] = useState(false);
  const pending = docs.filter(
    (d) =>
      d.owner &&
      d.versions.some(
        (v) =>
          !v.active &&
          !v.jobs.some(
            (j) => j.stage === "publish_document" && j.status === "succeeded",
          ),
      ),
  );
  const filteredDocs = (pendingOnly ? pending : docs).filter((document) =>
    document.title
      .toLocaleLowerCase()
      .includes(documentFilter.trim().toLocaleLowerCase()),
  );
  const [mode, setMode] = useState<Mode>(page >= 0 ? "chat" : "search");
  const [question, setQuestion] = useState("");
  const [elapsed, timing] = useState(0);
  const [response, setResponse] = useState<Result>();
  const [preview, setPreview] = useState<Preview>();
  const dialog = useRef<HTMLDialogElement>(null);
  const [target, setTarget] = useState<RecordInfo | "new">();
  const [progress, setProgress] = useState<number>();
  const key = useRef("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  function clear() {
    setResponse(undefined);
    setTarget(undefined);
    setPreview(undefined);
    setError("");
    setNotice("");
  }
  const [archiveEpoch, setArchiveEpoch] = useState(0);
  async function refresh() {
    setArchiveEpoch((n) => n + 1);
    clear();
    const next = await request<Workspace>(token, "workspace");
    if (!next.corpora.some((c) => c.id === corpus?.id)) setQuestion("");
    setArchiveEpoch((n) => n + 1);
    setWorkspace(next);
  }
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (status) {
      setResponse(undefined);
      setPreview(undefined);
      if ([401, 403, 404].includes(Number(status)))
        exit(failure(Number(status)));
      else setError(failure(Number(status)));
    } finally {
      setBusy(false);
      setProgress(undefined);
    }
  }
  function startUpload(doc: RecordInfo | "new") {
    clear();
    key.current = crypto.randomUUID();
    setTarget(doc);
  }
  return (
    <>
      {page < 0 && (
        <header>
          <nav>
            <Brand />
            <button className="plain" onClick={() => exit()}>
              <LogOut /> Sign out
            </button>
          </nav>
        </header>
      )}
      <main className="desk">
        <div className="bar">
          <div>
            <div className="breadcrumb">
              <span>Veridex</span>
              <ChevronRight />
              <span>{page >= 4 ? "Engineering" : "Workspace"}</span>
            </div>
            <h1>{pages[page] ?? "Document workspace"}</h1>
          </div>
          <label>
            Corpus
            <select
              disabled={busy || !corpus}
              value={corpus?.id ?? ""}
              onChange={(e) => {
                clear();
                setQuestion("");
                setPendingOnly(false);
                setDocumentFilter("");
                setSelected(e.target.value);
              }}
            >
              {workspace.corpora.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        {error && <p role="alert">{error}</p>}
        <p role="status">{busy ? "Working…" : notice}</p>
        {!corpus ? (
          <p>No collections available for this account.</p>
        ) : (
          <>
            {page >= 0 && ![1, 2, 3].includes(page) && (
              <Panel
                key={page}
                page={page}
                token={token}
                workspace={{ ...workspace, documents: docs }}
                go={go}
                research={(value = "") => {
                  clear();
                  setQuestion(value);
                  setMode("chat");
                  go(2);
                }}
                openDocument={(title) => {
                  clear();
                  setPendingOnly(false);
                  setDocumentFilter(title);
                  go(1);
                }}
              />
            )}
            {(page < 0 || page === 2) && (
              <section
                className="research-workspace"
                aria-label="Evidence research"
              >
                <div className="research-main">
                  <div className="query">
                    <div className="research-heading">
                      <div>
                        <h2>Research current evidence</h2>
                        <p>
                          {mode === "search"
                            ? "Locate approved source material."
                            : "Ask a focused question about this collection."}
                        </p>
                      </div>
                      <span className="scope-chip">
                        <ShieldCheck /> Scoped access
                      </span>
                    </div>
                    <div className="modes">
                      {(["search", "chat"] as const).map((m) => (
                        <button
                          key={m}
                          disabled={busy}
                          aria-pressed={mode === m}
                          onClick={() => {
                            clear();
                            setMode(m);
                          }}
                        >
                          {m === "search" ? (
                            <>
                              <Search />
                              Search
                            </>
                          ) : (
                            <>
                              <MessagesSquare />
                              Chat
                            </>
                          )}
                        </button>
                      ))}
                    </div>
                    <form
                      className="ask"
                      onSubmit={(e) => {
                        e.preventDefault();
                        clear();
                        const start = performance.now();
                        void run(async () => {
                          setResponse(
                            await request<Result>(
                              token,
                              page === 2 && mode === "chat"
                                ? "demo/ask"
                                : "query",
                              {
                                corpus_id: corpus.id,
                                question: question.trim(),
                                mode,
                              },
                            ),
                          );
                          timing(Math.round(performance.now() - start));
                        });
                      }}
                    >
                      <input
                        aria-label="Question"
                        placeholder={
                          mode === "search"
                            ? "Find a term, project or contract…"
                            : "Ask a question about this corpus…"
                        }
                        value={question}
                        maxLength={512}
                        disabled={busy}
                        onChange={(e) => {
                          setQuestion(e.target.value);
                          setResponse(undefined);
                          setPreview(undefined);
                        }}
                        required
                      />
                      <button disabled={busy || !question.trim()}>
                        {mode === "search" ? "Find sources" : "Ask"}{" "}
                        <ArrowRight />
                      </button>
                    </form>
                    {page === 2 && (
                      <>
                        {mode === "chat" && (
                          <div
                            className="prompts"
                            aria-label="Suggested research prompts"
                          >
                            <span className="prompt-label">Try a question</span>
                            {prompts.map((p) => (
                              <button
                                key={p}
                                className="plain"
                                disabled={busy}
                                onClick={() => {
                                  clear();
                                  setQuestion(p);
                                }}
                              >
                                {p}
                              </button>
                            ))}
                          </div>
                        )}
                      </>
                    )}
                    <small>
                      <ShieldCheck />{" "}
                      {mode === "search"
                        ? "Search current publications only."
                        : session.hosted
                          ? "Local, source-derived answers for supported structured questions. Unsupported questions abstain; use Search to inspect the evidence."
                          : "Each question is checked independently against current evidence."}
                    </small>
                  </div>
                  {response ? (
                    <article className="answer-panel" aria-live="polite">
                      <div className="answer-heading">
                        {response.status === "answered" ? (
                          <CheckCircle2 />
                        ) : (
                          <Info />
                        )}
                        <h2>
                          {(
                            {
                              insufficient: "Insufficient evidence",
                              conflict: "Conflicting evidence",
                              retrieval_only: "Sources only",
                              answered: "Answer",
                            } as Record<string, string>
                          )[response.status] ?? "Search results"}
                        </h2>
                      </div>
                      {response.text && <p>{response.text}</p>}
                      {page === 2 && (
                        <small>
                          Retrieval and validation round trip · {elapsed} ms
                        </small>
                      )}
                    </article>
                  ) : (
                    <div className="research-empty">
                      <Search />
                      <h3>
                        {busy
                          ? "Checking current publications…"
                          : "Your research starts here"}
                      </h3>
                      <p>
                        {busy
                          ? "Retrieving and validating sources."
                          : "Submit a question or search to inspect the available evidence."}
                      </p>
                    </div>
                  )}
                </div>
                <section
                  className="evidence-panel"
                  aria-label="Evidence sources"
                >
                  <div className="evidence-header">
                    <BookOpen />
                    <h2>Evidence</h2>
                    <span className="count">
                      {response?.sources.length ?? 0}
                    </span>
                  </div>
                  <p>
                    Open a source to inspect its exact location and excerpt.
                  </p>
                  {!response?.sources.length && (
                    <div className="evidence-empty">
                      {response
                        ? "No sources available for this result."
                        : "Sources will appear after a query."}
                    </div>
                  )}
                  {response?.sources.map((s) => (
                    <button
                      key={s.id}
                      className="citation"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          setPreview(
                            await request<Preview>(
                              token,
                              "sources/" + encodeURIComponent(s.id),
                            ),
                          );
                          dialog.current?.showModal();
                        })
                      }
                    >
                      <BookOpen />
                      <span>
                        <strong>{s.title}</strong>
                        <small>{s.locator}</small>
                      </span>
                      <ArrowUpRight />
                    </button>
                  ))}
                </section>
              </section>
            )}
            {(page < 0 || page === 1 || page === 3) && (
              <section className="document-section">
                <div className="bar">
                  <h2>
                    Documents <span className="count">{docs.length}</span>
                  </h2>
                  <div className="actions">
                    <button
                      disabled={busy}
                      className="plain"
                      onClick={() => void run(refresh)}
                    >
                      <RefreshCw /> Refresh
                    </button>
                    {corpus.upload && (
                      <button
                        disabled={busy}
                        onClick={() => startUpload("new")}
                      >
                        <Upload /> Upload document
                      </button>
                    )}
                  </div>
                </div>
                {target && (
                  <form
                    key={target === "new" ? "new" : target.id}
                    className="upload"
                    onChange={() => {
                      key.current = crypto.randomUUID();
                    }}
                    onSubmit={(e) => {
                      e.preventDefault();
                      const data = new FormData(e.currentTarget);
                      data.set("corpus_id", corpus.id);
                      data.set(
                        "metadata",
                        JSON.stringify({ title: data.get("title") }),
                      );
                      data.delete("title");
                      void run(async () => {
                        setProgress(0);
                        await upload(
                          token,
                          data,
                          target === "new" ? undefined : target.id,
                          key.current,
                          setProgress,
                        );
                        await refresh();
                        setNotice(
                          session.hosted
                            ? "Upload received and quarantined. A separate operator must review the synthetic file and approve each processing stage. Refresh to check status."
                            : "Upload received. Refresh to check processing status.",
                        );
                      });
                    }}
                  >
                    <h3>
                      {target === "new"
                        ? "New document"
                        : "New version of " + target.title}
                    </h3>
                    <label>
                      Document title
                      <input
                        required
                        name="title"
                        maxLength={200}
                        defaultValue={target === "new" ? "" : target.title}
                        readOnly={busy}
                      />
                    </label>
                    <label>
                      File
                      <input
                        required
                        name="file"
                        type="file"
                        accept=".pdf,.docx,.pptx,.xlsx,.eml"
                        disabled={busy}
                      />
                    </label>
                    {(page >= 0 || session.hosted) && (
                      <label>
                        <input type="checkbox" required />I confirm this
                        synthetic file may be extracted and normalized locally.
                      </label>
                    )}
                    {session.hosted && (
                      <p className="upload-policy">
                        PDF, Word, PowerPoint, spreadsheet or exported .eml
                        email with attachments. New files are quarantined until
                        a separate operator verifies their provenance and clears
                        the processing stages. No private material is sent to
                        Groq.
                      </p>
                    )}
                    {progress !== undefined && (
                      <label>
                        Upload progress {progress}%{" "}
                        <progress value={progress} max={100} />
                      </label>
                    )}
                    <div className="actions">
                      <button disabled={busy}>Upload</button>
                      <button
                        className="plain"
                        type="button"
                        disabled={busy}
                        onClick={clear}
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                )}
                {(pendingOnly || docs.some((d) => d.owner)) && (
                  <label className="review-filter">
                    <input
                      type="checkbox"
                      checked={pendingOnly}
                      onChange={(e) => setPendingOnly(e.target.checked)}
                    />{" "}
                    My documents with unpublished versions ({pending.length})
                  </label>
                )}
                {docs.length > 0 && (
                  <div className="document-filter">
                    <label htmlFor="document-filter-input">
                      Filter documents
                    </label>
                    <div>
                      <Search aria-hidden="true" />
                      <input
                        id="document-filter-input"
                        value={documentFilter}
                        onChange={(e) => setDocumentFilter(e.target.value)}
                        placeholder="Search document titles"
                        disabled={busy}
                      />
                      {documentFilter && (
                        <button
                          className="plain"
                          onClick={() => setDocumentFilter("")}
                        >
                          Clear filter
                        </button>
                      )}
                    </div>
                  </div>
                )}
                {!docs.length && <p>No documents in this corpus.</p>}
                {docs.length > 0 && !filteredDocs.length && (
                  <p>No matching documents.</p>
                )}
                {filteredDocs.map((doc) => (
                  <article className="doc" key={doc.id}>
                    <div className="bar">
                      <h3>
                        <FileText />
                        {doc.title}
                      </h3>
                      {doc.write && (
                        <button
                          className="plain"
                          disabled={busy}
                          onClick={() => startUpload(doc)}
                        >
                          Add version
                        </button>
                      )}
                    </div>
                    {doc.owner && (
                      <CompareVersions
                        key={archiveEpoch}
                        token={token}
                        doc={doc.id}
                        versions={doc.versions.filter((v) =>
                          v.jobs.some(
                            (j) =>
                              j.stage === "publish_document" &&
                              j.status === "succeeded",
                          ),
                        )}
                      />
                    )}
                    {doc.versions.map((v) => (
                      <div className="version" key={v.id}>
                        <strong>Version {v.ordinal}</strong>{" "}
                        {v.active && <span className="active">Current</span>}{" "}
                        <span>
                          {page >= 0 || session.hosted
                            ? "Original file · "
                            : ""}
                          {v.status}
                        </span>
                        {doc.owner &&
                          !v.active &&
                          !v.jobs.some(
                            (j) =>
                              j.stage === "publish_document" &&
                              j.status === "succeeded",
                          ) && (
                            <details>
                              <summary>Review identifiers</summary>
                              <p>
                                Document <code>{doc.id}</code>
                              </p>
                              <p>
                                Version <code>{v.id}</code>
                              </p>
                              {session.hosted && (
                                <p>
                                  Only a separate operator can approve the
                                  reviewed artifact.
                                </p>
                              )}
                            </details>
                          )}
                        {session.hosted &&
                          !v.active &&
                          v.status === "quarantined" && (
                            <span className="pending-review">
                              Awaiting operator review or processing
                            </span>
                          )}
                        {(page >= 0 || session.hosted) && v.active && (
                          <span>Published · Chunked · Indexed</span>
                        )}
                        {page >= 0 &&
                          v.jobs.some(
                            (j) =>
                              j.stage === "normalize_document" &&
                              j.status === "succeeded",
                          ) &&
                          !v.jobs.some(
                            (j) => j.stage === "publish_document",
                          ) && (
                            <span>
                              Awaiting approval{" "}
                              {doc.owner && (
                                <button
                                  disabled={busy}
                                  onClick={() =>
                                    void run(async () => {
                                      await request(
                                        token,
                                        "demo/approve/" + v.id,
                                        {},
                                      );
                                      await refresh();
                                      setNotice(
                                        "Approved. Refresh to check publication.",
                                      );
                                    })
                                  }
                                >
                                  Approve as owner
                                </button>
                              )}
                            </span>
                          )}
                        {doc.owner &&
                          v.jobs.some(
                            (j) =>
                              j.stage === "publish_document" &&
                              j.status === "succeeded",
                          ) && (
                            <VersionSearch
                              key={archiveEpoch}
                              token={token}
                              doc={doc.id}
                              version={v.id}
                              ordinal={v.ordinal}
                            />
                          )}
                        {(page === 1 ? [] : v.jobs).map((j) => (
                          <span key={j.id}>
                            {j.stage} · {j.status} {j.error}
                            {j.retry && (
                              <button
                                className="plain"
                                disabled={busy}
                                onClick={() =>
                                  void run(async () => {
                                    try {
                                      await request(
                                        token,
                                        "jobs/" +
                                          encodeURIComponent(j.id) +
                                          "/retry",
                                        {},
                                      );
                                    } catch (status) {
                                      if (status !== 409) throw status;
                                      await refresh();
                                      setNotice(
                                        "Retry unavailable. Job status refreshed.",
                                      );
                                      return;
                                    }
                                    await refresh();
                                    setNotice("Retry requested.");
                                  })
                                }
                              >
                                Retry
                              </button>
                            )}
                          </span>
                        ))}
                      </div>
                    ))}
                  </article>
                ))}
              </section>
            )}
          </>
        )}
        <dialog
          ref={dialog}
          aria-label="Source preview"
          onClose={() => setPreview(undefined)}
        >
          <div className="preview-top">
            <span>
              <ShieldCheck /> Authorized source
            </span>
            <button
              className="plain close"
              onClick={() => dialog.current?.close()}
            >
              <X /> Close preview
            </button>
          </div>
          <h2>{preview?.title}</h2>
          <small>{preview?.locator}</small>
          {preview && (
            <EvidenceReader
              key={preview.title + preview.locator}
              preview={preview}
            />
          )}
        </dialog>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  location.pathname === "/showcase" ? (
    <Showcase />
  ) : location.pathname === "/demo" ? (
    <Demo
      desk={(token, workspace, page, go, exit) => (
        <Desk
          key={token}
          session={{ token, workspace }}
          page={page}
          go={go}
          exit={exit}
        />
      )}
    />
  ) : (
    <App />
  ),
);
