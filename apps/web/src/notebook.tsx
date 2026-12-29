import { useState } from "react";

type Mode = "answer" | "query" | "generate";
type Entry = {
  id: number;
  question: string;
  mode: Mode;
  status: string;
  saved: boolean;
  rating?: "Useful" | "Needs review";
};
const modes = { answer: "Exact", query: "Search", generate: "AI research" };

function bounded(entries: Entry[]) {
  const recent = entries.filter((entry) => !entry.saved).slice(0, 10);
  return entries.filter((entry) => entry.saved || recent.includes(entry));
}

export function useNotebook() {
  const [entries, setEntries] = useState<Entry[]>([]);
  function record(question: string, mode: Mode, status: string) {
    setEntries((old) =>
      bounded([
        { question, mode, status, id: (old[0]?.id ?? 0) + 1, saved: false },
        ...old,
      ]),
    );
  }
  function update(entry: Entry) {
    setEntries((old) =>
      bounded(old.map((item) => (item.id === entry.id ? entry : item))),
    );
  }
  return { entries, record, update, clear: () => setEntries([]) };
}

export function Notebook({
  book,
  restore,
  disabled,
}: {
  book: ReturnType<typeof useNotebook>;
  restore: (question: string, mode: Mode) => void;
  disabled: boolean;
}) {
  const [savedOnly, setSavedOnly] = useState(false);
  const total = book.entries.filter((e) => e.saved).length;
  if (!book.entries.length) return null;
  return (
    <details className="research-book">
      <summary>Investigation history · {book.entries.length}</summary>
      <p>
        Keep up to ten recent questions and ten saved questions until reload.
        Ratings stay on this page. Restoring a question opens a draft.
      </p>
      <button
        disabled={disabled}
        type="button"
        aria-pressed={savedOnly}
        onClick={() => setSavedOnly(!savedOnly)}
      >
        Saved only ({total}/10)
      </button>
      <button
        disabled={disabled}
        type="button"
        onClick={() => {
          book.clear();
          setSavedOnly(false);
        }}
      >
        Clear history and saves
      </button>
      {savedOnly && !total && <p>No saved questions.</p>}
      <ol>
        {book.entries
          .filter((e) => !savedOnly || e.saved)
          .map((entry) => (
            <li key={entry.id}>
              <span>
                {modes[entry.mode]} · {entry.status.replaceAll("_", " ")}
              </span>
              <p>{entry.question}</p>
              <button
                type="button"
                disabled={disabled}
                onClick={() => restore(entry.question, entry.mode)}
              >
                Restore draft
              </button>
              <button
                type="button"
                aria-pressed={entry.saved}
                disabled={disabled || (!entry.saved && total >= 10)}
                onClick={() => book.update({ ...entry, saved: !entry.saved })}
              >
                {entry.saved ? "Unsave" : "Save question"}
              </button>
              {(["Useful", "Needs review"] as const).map((rating) => (
                <button
                  key={rating}
                  type="button"
                  disabled={disabled}
                  aria-pressed={entry.rating === rating}
                  onClick={() =>
                    book.update({
                      ...entry,
                      rating: entry.rating === rating ? undefined : rating,
                    })
                  }
                >
                  {rating}
                </button>
              ))}
            </li>
          ))}
      </ol>
    </details>
  );
}
