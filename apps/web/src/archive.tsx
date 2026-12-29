import { useRef, useState } from "react";
import { failure, request } from "./api";

type Matches = {
  version: string;
  ordinal: number;
  current: boolean;
  truncated: boolean;
  hits: { element: string; locator: string; excerpt: string }[];
};

export function VersionSearch({
  token,
  doc,
  version,
  ordinal,
}: {
  token: string;
  doc: string;
  version: string;
  ordinal: number;
}) {
  const [term, setTerm] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Matches>();
  const [error, setError] = useState("");
  const epoch = useRef(0);
  function reset() {
    ++epoch.current;
    setResult(undefined);
    setError("");
    setBusy(false);
  }
  async function search() {
    reset();
    const turn = epoch.current;
    setBusy(true);
    try {
      const reply = await request<Matches>(
        token,
        `documents/${doc}/versions/${version}/search`,
        { term: term.trim() },
      );
      if (reply.version !== version || reply.ordinal !== ordinal) throw 409;
      if (turn === epoch.current) setResult(reply);
    } catch (e) {
      if (turn === epoch.current) setError(failure(Number(e)));
    } finally {
      if (turn === epoch.current) setBusy(false);
    }
  }
  return (
    <details
      onToggle={(e) => {
        if (!e.currentTarget.open) {
          reset();
          setTerm("");
        }
      }}
    >
      <summary>Search version {ordinal}</summary>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && term.trim()) void search();
        }}
      >
        <label>
          Find text in version {ordinal}
          <input
            type="search"
            required
            maxLength={128}
            value={term}
            onChange={(e) => {
              reset();
              setTerm(e.target.value);
            }}
          />
        </label>
        <button disabled={!term.trim() || busy}>
          {busy ? "Searching…" : "Find matches"}
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {result && (
        <section aria-live="polite">
          <strong>
            {result.current ? "Current publication" : "Historical publication"}{" "}
            · v{ordinal}
          </strong>
          {!result.hits.length && <p>No matching text.</p>}
          {result.hits.map((hit) => (
            <blockquote
              key={hit.element}
              style={{
                margin: "12px 0",
                overflowWrap: "anywhere",
                whiteSpace: "pre-wrap",
              }}
            >
              <strong>{hit.locator}</strong>
              {"\n"}
              {hit.excerpt}
            </blockquote>
          ))}
          {result.truncated && (
            <p>Showing the first ten matches. Narrow the search to see more.</p>
          )}
        </section>
      )}
    </details>
  );
}
