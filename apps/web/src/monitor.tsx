import type { LiveTrace } from "./quality";
export type Sample = Pick<
  LiveTrace,
  "elapsed" | "mode" | "http" | "status" | "method"
> & { quota?: boolean };
export function appendSample(
  samples: Sample[],
  { elapsed, mode, http, status, method, quota }: Sample,
) {
  return [
    ...samples.slice(-49),
    { elapsed, mode, http, status, method, quota },
  ];
}
export function summary(samples: Sample[]) {
  const good = samples.filter(
    (s) =>
      s.http !== null &&
      s.http >= 200 &&
      s.http < 300 &&
      s.status !== "request_failed",
  );
  const times = good.map((s) => s.elapsed).sort((a, b) => a - b);
  const p95 = times.length ? times[Math.ceil(0.95 * times.length) - 1] : null;
  return {
    p95,
    failures: samples.length - good.length,
    quotas: good.filter((s) => s.quota === true).length,
    limited: samples.filter((s) => s.http === 429).length,
    slow: times.filter((t) => t > 5000).length,
    abstentions: good.filter((s) => s.status === "insufficient").length,
    unavailable: good.filter((s) => s.method === "unavailable").length,
  };
}
export function Monitor({
  samples,
  reset,
}: {
  samples: Sample[];
  reset: () => void;
}) {
  const { p95, failures, limited, quotas, slow, abstentions, unavailable } =
    summary(samples);
  if (!samples.length) return null;
  return (
    <section className="quality-live" aria-label="Session monitoring">
      <div className="quality-section-head">
        <div>
          <h2>Session monitoring</h2>
          <p>
            {samples.length} completed requests · latest 50 in this tab. Timing
            includes the network. Only successful HTTP responses with readable
            results count toward p95.
          </p>
        </div>
        <button className="quality-back" type="button" onClick={reset}>
          Reset metrics
        </button>
      </div>
      <dl className="quality-trace-metrics">
        <div>
          <dt>Browser p95</dt>
          <dd>{p95 === null ? "—" : p95 + " ms"}</dd>
        </div>
        <div>
          <dt>Over 5 seconds</dt>
          <dd>{slow}</dd>
        </div>
        <div>
          <dt>Request failures</dt>
          <dd>{failures}</dd>
        </div>
        <div>
          <dt>Insufficient evidence</dt>
          <dd>{abstentions}</dd>
        </div>
      </dl>
      <p>
        {limited} HTTP 429 responses among failures. {quotas} model quota
        refusals. {unavailable} responses marked unavailable. A withheld answer
        may also count as insufficient evidence.
      </p>
      {p95 !== null && p95 > 5000 && (
        <p role="status">
          Session p95 exceeds five seconds. Inspect the latest trace before
          drawing conclusions from this sample.
        </p>
      )}
    </section>
  );
}
