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

type Change = {
  element: string;
  locator: string;
  excerpt: string;
  clipped: boolean;
};
type Diff = {
  earlier: number;
  later: number;
  removed: Change[];
  added: Change[];
  removed_count: number;
  added_count: number;
};
export function CompareVersions({
  token,
  doc,
  versions,
}: {
  token: string;
  doc: string;
  versions: { id: string; ordinal: number }[];
}) {
  const options = [...versions].sort((a, b) => a.ordinal - b.ordinal);
  const [first, setFirst] = useState(options[0]?.id);
  const [last, setLast] = useState(options.at(-1)?.id);
  const [diff, setDiff] = useState<Diff>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const epoch = useRef(0);
  if (options.length < 2) return null;
  function clear() {
    ++epoch.current;
    setDiff(undefined);
    setError("");
    setBusy(false);
  }
  const left = options.find((v) => v.id === first);
  const right = options.find((v) => v.id === last);
  async function compare() {
    if (!left || !right || left.ordinal >= right.ordinal || busy) return;
    clear();
    const turn = epoch.current;
    setBusy(true);
    try {
      const result = await request<Diff>(token, `documents/${doc}/compare`, {
        earlier: first,
        later: last,
      });
      if (result.earlier !== left.ordinal || result.later !== right.ordinal)
        throw 409;
      if (turn === epoch.current) setDiff(result);
    } catch (e) {
      if (turn === epoch.current) setError(failure(Number(e)));
    } finally {
      if (turn === epoch.current) setBusy(false);
    }
  }
  return (
    <details
      className="revision-comparison"
      onToggle={(e) => {
        if (!e.currentTarget.open) clear();
      }}
    >
      <summary>Compare approved versions</summary>
      <p>
        Compare extracted lines and cells by location. Moves can appear as
        removals and additions. Formatting and line order are excluded.
      </p>
      <div className="revision-controls">
        {["Earlier", "Later"].map((label, i) => (
          <label key={label}>
            {label} version
            <select
              value={i ? last : first}
              onChange={(e) => {
                clear();
                (i ? setLast : setFirst)(e.target.value);
              }}
            >
              {options.map((v) => (
                <option key={v.id} value={v.id}>
                  v{v.ordinal}
                </option>
              ))}
            </select>
          </label>
        ))}
        <button
          disabled={busy || !left || !right || left.ordinal >= right.ordinal}
          onClick={() => void compare()}
        >
          {busy ? "Comparing…" : "Compare"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {diff && (
        <section aria-live="polite">
          {diff.added_count + diff.removed_count === 0 ? (
            <p>No changes in compared text or cells.</p>
          ) : (
            <div className="revision-columns">
              {(["removed", "added"] as const).map((key) => (
                <article key={key}>
                  <strong>
                    {key === "removed"
                      ? `Removed from v${diff.earlier}`
                      : `Added in v${diff.later}`}{" "}
                    ·{" "}
                    {diff[key === "removed" ? "removed_count" : "added_count"]}
                  </strong>
                  {diff[key].map((c, i) => (
                    <blockquote key={c.element + i}>
                      <small>{c.locator}</small>
                      <br />
                      {c.excerpt}
                      {c.clipped ? "…" : ""}
                    </blockquote>
                  ))}
                </article>
              ))}
            </div>
          )}
          {(diff.added_count > 20 || diff.removed_count > 20) && (
            <p>Showing the first 20 changes per version.</p>
          )}
        </section>
      )}
    </details>
  );
}
