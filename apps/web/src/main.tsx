import { useRef, useState } from "react";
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
} from "lucide-react";
import {
  request,
  upload,
  failure,
  type Preview,
  type Workspace,
  type Result,
  type RecordInfo,
} from "./api";
import "./styles.css";
import { Demo, Panel, pages, prompts } from "./demo";

type Session = { token: string; workspace: Workspace };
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
            const token = String(
              new FormData(e.currentTarget).get("token"),
            ).trim();
            setBusy(true);
            setError("");
            try {
              const workspace = await request<Workspace>(token, "workspace");
              current.current = { token, workspace };
              setSession(current.current);
            } catch (status) {
              setError(failure(Number(status)));
            } finally {
              setBusy(false);
            }
          }}
        >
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
          {error && <p role="alert">{error}</p>}
          <button disabled={busy}>
            Sign in <ArrowRight />
          </button>
        </form>
        <small>
          <ShieldCheck /> Your token stays in memory until sign out or reload.
        </small>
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
  async function refresh() {
    clear();
    const next = await request<Workspace>(token, "workspace");
    if (!next.corpora.some((c) => c.id === corpus?.id)) setQuestion("");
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
            <span className="eyebrow">Knowledge base</span>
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
                workspace={workspace}
                go={go}
              />
            )}
            {(page < 0 || page === 2) && (
              <section className="query">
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
                {page === 2 && (
                  <>
                    <p>
                      BM25 retrieval · validated contract clauses and Q3
                      calculations. Local inference is optional.
                    </p>
                    {mode === "chat" && (
                      <div className="prompts">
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
                          page === 2 && mode === "chat" ? "demo/ask" : "query",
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
                    }}
                    required
                  />
                  <button disabled={busy || !question.trim()}>
                    {mode === "search" ? "Find sources" : "Ask"} <ArrowRight />
                  </button>
                </form>
                <small>
                  <ShieldCheck />{" "}
                  {mode === "search"
                    ? "Search current publications only."
                    : "Each question is checked independently against current evidence."}
                </small>
                {response && (
                  <article aria-live="polite">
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
                    {page === 2 && (
                      <small>
                        Retrieval and validation round trip · {elapsed} ms
                      </small>
                    )}
                    {response.text && <p>{response.text}</p>}
                    {response.sources.map((s) => (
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
                        {s.title} · {s.locator} <ArrowUpRight />
                      </button>
                    ))}
                  </article>
                )}
              </section>
            )}
            {(page < 0 || page === 1 || page === 3) && (
              <section>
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
                          "Upload received. Refresh to check processing status.",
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
                        accept=".pdf,.docx,.pptx,.xlsx"
                        disabled={busy}
                      />
                    </label>
                    {page >= 0 && (
                      <label>
                        <input type="checkbox" required />I confirm this
                        synthetic file may be extracted and normalized locally.
                      </label>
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
                {!docs.length && <p>No documents in this corpus.</p>}
                {docs.map((doc) => (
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
                    {doc.versions.map((v) => (
                      <div className="version" key={v.id}>
                        <strong>Version {v.ordinal}</strong>{" "}
                        {v.active && <span className="active">Current</span>}{" "}
                        <span>
                          {page >= 0 ? "Original file · " : ""}
                          {v.status}
                        </span>
                        {page >= 0 && v.active && (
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
          <button
            className="plain close"
            onClick={() => dialog.current?.close()}
          >
            <X /> Close preview
          </button>
          <h2>{preview?.title}</h2>
          <small>{preview?.locator}</small>
          <pre>{preview?.text}</pre>
        </dialog>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  location.pathname === "/demo" ? (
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
