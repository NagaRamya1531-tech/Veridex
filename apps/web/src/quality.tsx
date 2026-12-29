import { Monitor, type Sample } from "./monitor";
import {
  ArrowLeft,
  ArrowUpRight,
  CheckCircle2,
  Gauge,
  ShieldCheck,
} from "lucide-react";
import evidence from "./quality-data.json";
import "./quality.css";

export type LiveTrace = {
  trace: string | null;
  http: number | null;
  elapsed: number;
  mode: "answer" | "query" | "generate";
  status: string;
  method: string;
  citations: number | null;
};

const base =
  "https://github.com/NagaRamya1531-tech/Veridex/blob/main/docs/milestones/";
const links = {
  M19: base + "M19.md",
  M26: base + "M26.md",
  M27: base + "M27.md",
};

function EvidenceLink({ milestone }: { milestone: keyof typeof links }) {
  return (
    <a href={links[milestone]} target="_blank" rel="noreferrer">
      Review {milestone} evidence <ArrowUpRight aria-hidden="true" />
    </a>
  );
}

export function Quality({
  trace,
  samples,
  reset,
  back,
}: {
  trace?: LiveTrace;
  samples: Sample[];
  reset: () => void;
  back: () => void;
}) {
  const { openai, groq_frozen: groq, hosted, limits } = evidence;
  return (
    <main className="quality-view" aria-label="Engineering evidence">
      <div className="quality-head">
        <button type="button" className="quality-back" onClick={back}>
          <ArrowLeft aria-hidden="true" /> Back to research
        </button>
        <p className="showcase-eyebrow">
          <Gauge aria-hidden="true" /> ENGINEERING EVIDENCE
        </p>
        <h1>
          Built to be <span>verified.</span>
        </h1>
        <p>
          Separate frozen evaluations from live requests. Inspect exactly what
          was measured, the cost boundary, and the limits of this synthetic
          showcase.
        </p>
      </div>
      <Monitor samples={samples} reset={reset} />
      <section className="quality-live" aria-label="Latest request">
        <div className="quality-section-head">
          <div>
            <h2>Latest request</h2>
            <p>
              Actual browser-observed timing and server correlation ID, this
              session only.
            </p>
          </div>
          <span className="quality-tag">Live session</span>
        </div>
        {trace ? (
          <>
            <dl className="quality-trace-metrics">
              <div>
                <dt>HTTP response</dt>
                <dd>{trace.http ?? "No response"}</dd>
              </div>
              <div>
                <dt>Elapsed</dt>
                <dd>{(trace.elapsed / 1000).toFixed(2)} s</dd>
              </div>
              <div>
                <dt>Outcome</dt>
                <dd>{trace.status.replaceAll("_", " ")}</dd>
              </div>
              <div>
                <dt>Citations returned</dt>
                <dd>{trace.citations ?? "—"}</dd>
              </div>
            </dl>
            <div className="quality-trace-id">
              <div>
                <small>TRACE ID · {trace.mode}</small>
                <code>{trace.trace ?? "Unavailable"}</code>
              </div>
              <span>{trace.method.replaceAll("_", " ")}</span>
            </div>
            <p className="quality-help">
              Timing includes network and server processing. A trace ID
              correlates sanitized operator logs; no query text, document
              excerpts, credentials or private telemetry are displayed here.
            </p>
          </>
        ) : (
          <div className="quality-empty">
            Run a question or evidence search to see its actual response and
            trace.{" "}
            <button type="button" onClick={back}>
              Start research <ArrowUpRight aria-hidden="true" />
            </button>
          </div>
        )}
      </section>
      <section aria-label="Recorded benchmark results">
        <div className="quality-section-head">
          <div>
            <h2>Measured quality</h2>
            <p>
              Recorded release evidence · {evidence.verified_on} · small
              synthetic benchmarks, not production accuracy.
            </p>
          </div>
          <span className="quality-tag neutral">Historical</span>
        </div>
        <div className="quality-grid">
          <article className="quality-card">
            <small>OpenAI · owner-reported frozen evaluation</small>
            <strong>
              {openai.correct}
              <span>/{openai.cases}</span>
            </strong>
            <p>
              Correct cases. {openai.citation_support * 100}% citation support
              on this benchmark.
            </p>
            <div className="quality-meter">
              <i
                style={{ width: `${(100 * openai.correct) / openai.cases}%` }}
              />
            </div>
            <dl>
              <div>
                <dt>Query p95</dt>
                <dd>{(openai.query_p95_ms / 1000).toFixed(2)} s</dd>
              </div>
              <div>
                <dt>Reported-token estimate</dt>
                <dd>${openai.estimated_usd}</dd>
              </div>
            </dl>
            <EvidenceLink milestone="M19" />
          </article>
          <article className="quality-card">
            <small>Groq Free · owner-reported frozen evaluation</small>
            <strong>
              {groq.correct}
              <span>/{groq.cases}</span>
            </strong>
            <p>Correct selection, conflict and abstention cases.</p>
            <div className="quality-meter">
              <i style={{ width: `${(100 * groq.correct) / groq.cases}%` }} />
            </div>
            <dl>
              <div>
                <dt>Model</dt>
                <dd>{groq.model}</dd>
              </div>
              <div>
                <dt>Scope</dt>
                <dd>Independent synthetic fixtures</dd>
              </div>
            </dl>
            <EvidenceLink milestone="M26" />
          </article>
          <article className="quality-card">
            <small>Hosted · current synthetic corpus</small>
            <strong>
              {hosted.provider_correct}
              <span>/{hosted.provider_cases}</span>
            </strong>
            <p>
              Provider-mode cases, including {hosted.model_cases} real model
              selections.
            </p>
            <div className="quality-meter">
              <i
                style={{
                  width: `${(100 * hosted.provider_correct) / hosted.provider_cases}%`,
                }}
              />
            </div>
            <dl>
              <div>
                <dt>Model request range</dt>
                <dd>
                  {(Math.min(...hosted.model_request_ms) / 1000).toFixed(2)}–
                  {(Math.max(...hosted.model_request_ms) / 1000).toFixed(2)} s
                </dd>
              </div>
              <div>
                <dt>Exact-answer cases</dt>
                <dd>
                  {hosted.exact_correct}/{hosted.exact_cases}
                </dd>
              </div>
            </dl>
            <EvidenceLink milestone="M27" />
          </article>
        </div>
        <p className="quality-help">
          Different corpora, tasks and measurement boundaries; these results are
          not a head-to-head model comparison or service-level guarantee.
        </p>
      </section>
      <section
        className="quality-lower"
        aria-label="Boundaries and operational evidence"
      >
        <article className="quality-card quality-controls">
          <h2>
            <ShieldCheck aria-hidden="true" /> Authorization & ingestion
          </h2>
          <ul>
            <li>
              <CheckCircle2 aria-hidden="true" />
              <span>Reviewed email + PDF pipeline</span>
              <strong>{hosted.ingestion_stages}/6 stages</strong>
            </li>
            <li>
              <CheckCircle2 aria-hidden="true" />
              <span>Private grant tests, before / after</span>
              <strong>
                {hosted.private_before_checks} / {hosted.private_after_checks}
              </strong>
            </li>
            <li>
              <CheckCircle2 aria-hidden="true" />
              <span>Hosted public retrieval & admission</span>
              <strong>{hosted.retrieval_checks} checks</strong>
            </li>
            <li>
              <CheckCircle2 aria-hidden="true" />
              <span>Conflict and missing evidence</span>
              <strong>
                {hosted.conflict_cases + hosted.abstention_cases} cases
              </strong>
            </li>
          </ul>
          <EvidenceLink milestone="M27" />
        </article>
        <article className="quality-card quality-controls">
          <h2>
            <Gauge aria-hidden="true" /> Budget & capacity
          </h2>
          <ul>
            <li>
              <span>Provider calls · rolling minute / day</span>
              <strong>
                {limits.calls_per_minute} / {limits.calls_per_day}
              </strong>
            </li>
            <li>
              <span>Estimated tokens · minute / day</span>
              <strong>
                {limits.tokens_per_minute.toLocaleString()} /{" "}
                {limits.tokens_per_day.toLocaleString()}
              </strong>
            </li>
            <li>
              <span>Public concurrent requests</span>
              <strong>{limits.public_concurrency}</strong>
            </li>
            <li>
              <span>Private external inference</span>
              <strong>Disabled</strong>
            </li>
          </ul>
          <p>
            Reservations survive restarts. No provider charge figure is inferred
            from quota. Exact answers and search remain available when AI is
            capped.
          </p>
          <EvidenceLink milestone="M26" />
        </article>
      </section>
      <footer className="showcase-footer">
        Reviewed synthetic evidence · Versioned evaluations · No production SLA
      </footer>
    </main>
  );
}
