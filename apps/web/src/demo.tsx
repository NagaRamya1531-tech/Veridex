import { useState, useEffect } from "react";
import {
  Activity,
  Library,
  MessagesSquare,
  FlaskConical,
  ChartColumn,
  Workflow,
  LayoutDashboard,
  ArrowUpRight,
  FileText,
  ShieldCheck,
  CircleDot,
} from "lucide-react";
import { request, failure, type Workspace } from "./api";
import "./demo.css";

export const pages = [
  "Overview",
  "Document library",
  "Ask Veridex",
  "Processing and jobs",
  "Retrieval experiments",
  "Evaluation results",
  "System health",
];
const icons = [
  LayoutDashboard,
  Library,
  MessagesSquare,
  Workflow,
  FlaskConical,
  ChartColumn,
  Activity,
];
export const prompts = [
  "What is the contract ceiling for supplier CTR-044?",
  "What is the remaining budget for project PRJ-001?",
  "What percentage of the approved budget has been used?",
  "Which document version is currently approved?",
  "What is the total for invoice INV-072?",
  "Does the available evidence support this claim?",
];
export function Demo({
  desk,
}: {
  desk: (
    token: string,
    workspace: Workspace,
    page: number,
    go: (i: number) => void,
    exit: () => void,
  ) => React.ReactNode;
}) {
  const [token, role] = useState("reader"),
    [workspace, set] = useState<Workspace>(),
    [page, go] = useState(0),
    [error, fail] = useState("");
  useEffect(() => {
    let current = true;
    request<Workspace>(token, "workspace")
      .then((w) => {
        if (current) set(w);
      })
      .catch((s) => {
        if (current) fail(failure(s));
      });
    return () => {
      current = false;
    };
  }, [token]);
  return (
    <div className="portfolio">
      <aside>
        <strong className="brand">
          <Library /> Veridex
        </strong>
        <div className="workspace-profile">
          <div className="profile-mark" aria-hidden="true">
            M
          </div>
          <div>
            <strong>Meridian</strong>
            <span>Synthetic workspace</span>
          </div>
        </div>
        <label className="identity-select">
          Demo role
          <select
            value={token}
            onChange={(e) => {
              set(undefined);
              fail("");
              go(0);
              role(e.target.value);
            }}
          >
            {Object.entries({
              owner: "Administrator · owner",
              editor: "Editor",
              reader: "Analyst · reader",
              outsider: "Restricted outsider",
            }).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <nav aria-label="Workspace">
          <div className="nav-label">Workspace</div>
          {pages.map((label, i) => {
            const Icon = icons[i];
            return (
              <div className="nav-item" key={label}>
                {i === 4 && <div className="nav-label">Engineering</div>}
                <button
                  aria-current={page === i ? "page" : undefined}
                  onClick={() => go(i)}
                >
                  <Icon />
                  {label}
                </button>
              </div>
            );
          })}
        </nav>
        <div className="local-notice">
          <ShieldCheck />
          <div>
            <strong>Local demo</strong>
            <span>Simulated identities · synthetic records only</span>
          </div>
        </div>
      </aside>
      {workspace ? (
        desk(token, workspace, page, go, () => {
          set(undefined);
          fail("Access changed. Reload to refresh permissions.");
        })
      ) : (
        <main className="desk" role="status">
          {error || "Loading workspace…"}
        </main>
      )}
    </div>
  );
}
type Score = {
  coverage: number;
  n: number;
  calls: number;
  mean_tokens: number;
  p50_p95_ms: number[];
  scores: {
    at3: { recall: number; mrr: number; ndcg: number };
    at10: { recall: number };
  };
  negatives: Record<string, boolean>;
};
type Trace = {
  question: string;
  reformulation: string;
  id: string;
  policy: string;
  modes: string[];
  limit: number;
  budget: number;
  route: string;
  calls: number;
  ranked: string[];
  keys: string[];
  tokens: number;
  ms: number;
};
type Metrics = {
  summary: Record<string, Score>;
  results: Trace[];
  evaluation: Record<
    string,
    {
      n: number;
      answerable: number;
      at10: { recall: number };
      means: { coverage: number; correct: number; citation_coverage: number };
      p50_p95_ms: number[];
    }
  >;
  bm25: unknown;
};
export function Panel({
  token,
  page,
  workspace,
  go,
  research,
  openDocument,
}: {
  token: string;
  page: number;
  workspace: Workspace;
  go: (i: number) => void;
  research: (question?: string) => void;
  openDocument: (title: string) => void;
}) {
  const [metrics, set] = useState<Metrics>(),
    [health, status] = useState<Record<string, string>>(),
    [error, fail] = useState(""),
    [choice, select] = useState(0),
    [latency, time] = useState(0);
  useEffect(() => {
    let active = true;
    const start = performance.now();
    if (page === 6)
      request<Record<string, string>>(token, "demo/status")
        .then((h) => {
          if (active) {
            status(h);
            time(Math.round(performance.now() - start));
          }
        })
        .catch((s) => {
          if (active) fail(failure(s));
        });
    if (page === 4 || page === 5)
      request<Metrics>(token, "demo/metrics")
        .then((m) => {
          if (active) set(m);
        })
        .catch((s) => {
          if (active) fail(failure(s));
        });
    return () => {
      active = false;
    };
  }, [page, token]);
  const versions = workspace.documents.flatMap((d) => d.versions),
    jobs = versions.flatMap((v) => v.jobs);
  const totals = {
    "Visible documents": workspace.documents.length,
    "Indexed versions": versions.filter((v) => v.active).length,
    "Queued jobs": jobs.filter((j) => j.status === "queued").length,
  };
  if (error) return <p role="alert">{error}</p>;
  if (page === 0 || page === 6)
    return (
      <>
        <div className="stats">
          {Object.entries(totals).map(([k, v]) => (
            <article className="doc" key={k}>
              {k}
              <h2>{v}</h2>
            </article>
          ))}
        </div>
        {page === 0 ? (
          <>
            <div className="overview-grid">
              <section className="research-launch">
                <div className="section-kicker">
                  <MessagesSquare /> Evidence research
                </div>
                <h2>Find the evidence behind the decision.</h2>
                <p>
                  {versions.length
                    ? "Explore Project Horizon's financial records, contracts and revisions. Every available source is scoped to the current identity."
                    : "No documents in this corpus."}
                </p>
                <button onClick={() => research()}>
                  Start research <ArrowUpRight />
                </button>
                <div className="launch-examples">
                  <span>Investigate</span>
                  {[
                    ["Budget utilization", prompts[2]],
                    ["Contract ceilings", prompts[0]],
                    ["Invoice conflicts", prompts[4]],
                  ].map(([label, question]) => (
                    <button key={label} onClick={() => research(question)}>
                      {label}
                    </button>
                  ))}
                </div>
              </section>
              <section className="recent-documents">
                <div className="section-head">
                  <h2>Current evidence</h2>
                  <button className="plain" onClick={() => openDocument("")}>
                    View library <ArrowUpRight />
                  </button>
                </div>
                {workspace.documents.filter((d) =>
                  d.versions.some((v) => v.active),
                ).length ? (
                  <ul className="recent-list">
                    {workspace.documents
                      .filter((d) => d.versions.some((v) => v.active))
                      .slice(0, 5)
                      .map((d) => (
                        <li key={d.id}>
                          <button
                            className="plain recent-link"
                            onClick={() => openDocument(d.title)}
                          >
                            <FileText />
                            <span>
                              <strong>{d.title}</strong>
                              <span>
                                Version{" "}
                                {d.versions.find((v) => v.active)?.ordinal} ·
                                Current
                              </span>
                            </span>
                            <ArrowUpRight />
                          </button>
                        </li>
                      ))}
                  </ul>
                ) : (
                  <p>No current publications.</p>
                )}
              </section>
            </div>
            <section className="overview-operations">
              <div className="section-head">
                <h2>Knowledge operations</h2>
                <button className="plain" onClick={() => go(3)}>
                  View jobs <ArrowUpRight />
                </button>
              </div>
              <div className="pipeline-strip">
                {[
                  "Original",
                  "Extracted",
                  "Normalized",
                  "Published",
                  "Indexed",
                ].map((stage) => (
                  <div key={stage}>
                    <CircleDot />
                    <span>{stage}</span>
                  </div>
                ))}
              </div>
              <p>
                Review versions, approvals and processing failures in the
                document pipeline.
              </p>
            </section>
          </>
        ) : health ? (
          <article className="doc">
            {Object.entries(health).map(([k, v]) => (
              <p className="version" key={k}>
                {k} <strong>{v}</strong>
              </p>
            ))}
            <p className="version">Readiness round trip · {latency} ms</p>
            <button onClick={() => go(3)}>View jobs</button>
          </article>
        ) : (
          <p>Checking services…</p>
        )}
      </>
    );
  if (!metrics) return <p>Loading recorded results…</p>;
  const row = metrics.results[choice];
  return (
    <article className="doc">
      <small>OFFLINE · M15-v1 · committed 20 December 2026</small>
      <p>
        14 Meridian questions per policy, 8 with gold evidence. BM25 and local
        LSA fusion. No live provider. Serving uses BM25 with lexical reranking.
      </p>
      {page === 4 ? (
        <>
          <label>
            Recorded trial
            <select value={choice} onChange={(e) => select(+e.target.value)}>
              {metrics.results.map((r, i) => (
                <option key={i} value={i}>
                  {r.id} · {r.policy} · {r.budget} tokens
                </option>
              ))}
            </select>
          </label>
          <h2>{row.question}</h2>
          {Object.entries({
            Route: row.route,
            Searches: row.calls + " · " + row.modes.join(" → "),
            "Reformulation from policy rules": row.reformulation,
            Scope:
              "Fixture snapshot rechecked before and after retrieval, ranking and packing",
            "Final ranking": row.ranked.join(" → ") || "No candidates retained",
            Context:
              row.tokens +
              " / " +
              row.budget +
              " tokens · " +
              row.limit +
              " units maximum",
            "Final evidence": row.keys.join(", ") || "Withheld · empty context",
            Elapsed: row.ms + " ms",
          }).map(([k, v]) => (
            <p className="version" key={k}>
              <strong>{k}</strong>
              {v}
            </p>
          ))}
        </>
      ) : (
        <>
          <p>
            Corrective and adaptive routing lost evidence at both budgets.
            Neither qualified for serving.
          </p>
          <div className="scroll" tabIndex={0}>
            <table>
              <thead>
                <tr>
                  {[
                    "Units / tokens / policy",
                    "Recall@3",
                    "MRR@3",
                    "nDCG@3",
                    "Recall@10",
                    "Coverage",
                    "Searches",
                    "Mean tokens",
                    "p50 / p95 ms",
                    "Negative checks",
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Object.entries(metrics.summary).map(([k, v]) => (
                  <tr key={k}>
                    <th>{k}</th>
                    {[
                      v.scores.at3.recall,
                      v.scores.at3.mrr,
                      v.scores.at3.ndcg,
                      v.scores.at10.recall,
                      v.coverage,
                      v.calls,
                      v.mean_tokens.toFixed(1),
                      v.p50_p95_ms.join(" / "),
                      Object.values(v.negatives).filter(Boolean).length +
                        " / " +
                        Object.keys(v.negatives).length,
                    ].map((n, i) => (
                      <td key={i}>{n}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details>
            <summary>M09 · BM25 · 14 queries · Dec 19</summary>
            <pre>{JSON.stringify(metrics.bm25, null, 2)}</pre>
          </details>
          <details>
            <summary>
              M12 · 30 questions · signed hash and lexical controls · Dec 20
            </summary>
            <div className="scroll" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    {[
                      "Split / policy",
                      "Questions",
                      "Answerable",
                      "Recall@10",
                      "Gold coverage",
                      "Exact",
                      "Citation coverage",
                      "p50 / p95 ms",
                    ].map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(metrics.evaluation).map(([name, item]) => (
                    <tr key={name}>
                      <th>{name}</th>
                      <td>{item.n}</td>
                      <td>{item.answerable}</td>
                      {[
                        item.at10.recall,
                        item.means.coverage,
                        item.means.correct,
                        item.means.citation_coverage,
                      ].map((v, i) => (
                        <td key={i}>
                          {v == null ? "—" : (100 * v).toFixed(1) + "%"}
                        </td>
                      ))}
                      <td>{item.p50_p95_ms.join(" / ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
          <p>
            M14 local load test · 40 requests at concurrency four, zero
            authorization mismatches. Reader p50 / p95 was 292.55 / 438.68 ms.
            M12 validated operand quotes and source support on 2 of 2 answered
            Q3 questions. Citation coverage was 2 of 14 answerable cases. Live
            provider behavior remains unverified.
          </p>
        </>
      )}
    </article>
  );
}
