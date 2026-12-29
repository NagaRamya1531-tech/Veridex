import { useState } from "react";
import type { Preview } from "./api";
import "./evidence-reader.css";

import {
  type Cell,
  columnLabel,
  evidenceSegments,
  matches,
  repeatedLineIndices,
} from "./evidence-model";

function CellContent({ cell, matched }: { cell: Cell; matched: boolean }) {
  const value =
    cell.presence === "unknown"
      ? "Unknown value"
      : cell.presence === "empty"
        ? "Empty cell"
        : cell.raw || cell.formula || "Value not present";
  return (
    <>
      <span className="evidence-coordinate">{cell.address}</span>
      {matched ? <mark>{value}</mark> : <span>{value}</span>}
      {cell.presence === "formula" && (
        <small>
          Formula
          {cell.formula && cell.formula !== value ? ": " + cell.formula : ""}
          {cell.cached !== undefined
            ? " · cached: " + cell.cached
            : " · not recalculated"}
        </small>
      )}
      {cell.currency || cell.unit ? (
        <small>{cell.currency || cell.unit}</small>
      ) : null}
    </>
  );
}

function Grid({
  cells,
  question,
  answer,
}: {
  cells: Cell[];
  question: string;
  answer: string;
}) {
  const rows = [...new Set(cells.map((cell) => cell.row))].sort(
    (a, b) => a - b,
  );
  const columns = [...new Set(cells.map((cell) => cell.column))].sort(
    (a, b) => a - b,
  );
  const byAddress = new Map(cells.map((cell) => [cell.address, cell]));
  const matched = cells.filter((cell) => matches(cell, question, answer));
  const matchingAddresses = new Set(matched.map((cell) => cell.address));
  return (
    <div className="evidence-grid">
      <div className="evidence-grid-meta">
        <strong>Workbook excerpt</strong>
        <span>{cells.length} source cells</span>
      </div>
      {matched.length > 0 && (
        <p className="evidence-match-note">
          Highlighted matches: {matched.map((cell) => cell.address).join(", ")}.
          Check the source context; highlighting is not a claim of relevance.
        </p>
      )}
      <div
        className="evidence-grid-scroll"
        role="region"
        aria-label="Scrollable source cells"
        tabIndex={0}
      >
        <table aria-label="Source workbook cells">
          <thead>
            <tr>
              <th scope="col">Row</th>
              {columns.map((col) => (
                <th scope="col" key={col}>
                  {columnLabel(col)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row}>
                <th scope="row">{row}</th>
                {columns.map((col) => {
                  const address = columnLabel(col) + row;
                  const cell = byAddress.get(address);
                  return (
                    <td
                      key={address}
                      className={
                        matchingAddresses.has(address)
                          ? "evidence-matched-cell"
                          : undefined
                      }
                      aria-label={
                        cell
                          ? undefined
                          : address + ": not included in this excerpt"
                      }
                    >
                      {cell ? (
                        <CellContent
                          cell={cell}
                          matched={matchingAddresses.has(address)}
                        />
                      ) : (
                        <span className="evidence-unavailable">
                          Not included
                        </span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Inspector({ preview, cells }: { preview: Preview; cells?: Cell[] }) {
  const [filter, setFilter] = useState("");
  const [index, setIndex] = useState(0);
  const kind = cells
    ? "cells"
    : /^v\d+(?: · Slide \d+(?: · Shape \d+)?)+$/.test(preview.locator)
      ? "slide lines"
      : /^v\d+(?: · Page \d+)+$/.test(preview.locator)
        ? "page lines"
        : undefined;
  if (!kind || preview.locator.includes(" · Email ")) return null;
  const entries = cells
    ? cells.map((cell) => ({
        label: cell.address,
        value: cell.formula ?? cell.raw,
        detail: cell.presence,
      }))
    : preview.text
        .split("\n")
        .map((value, i) => ({
          label: "Excerpt line " + (i + 1),
          value,
          detail: "",
        }))
        .filter((entry) => entry.value.trim());
  const term = filter.trim().toLowerCase();
  const hits = entries.filter(
    ({ label, value }) =>
      (cells && label.toLowerCase().includes(term)) ||
      value.toLowerCase().includes(term),
  );
  const current = hits[index];
  return (
    <details className="excerpt-inspector">
      <summary>Inspect {kind}</summary>
      <label>
        Find in this excerpt
        <input
          type="search"
          autoComplete="off"
          maxLength={128}
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value);
            setIndex(0);
          }}
        />
      </label>
      <div className="excerpt-controls">
        <button
          type="button"
          disabled={index === 0}
          onClick={() => setIndex(index - 1)}
        >
          Previous
        </button>
        <span>
          {hits.length ? index + 1 : 0} of {hits.length}
        </span>
        <button
          type="button"
          disabled={index + 1 >= hits.length}
          onClick={() => setIndex(index + 1)}
        >
          Next
        </button>
      </div>
      <div role="status" aria-atomic="true">
        {current ? (
          <>
            <strong>{current.label}</strong> {current.detail}
            <code>{current.value}</code>
          </>
        ) : (
          "No matches in this excerpt"
        )}
      </div>
    </details>
  );
}

export function EvidenceReader({
  preview,
  question = "",
  answer = "",
}: {
  preview: Preview;
  question?: string;
  answer?: string;
}) {
  const [raw, setRaw] = useState(false);
  const segments = evidenceSegments(preview.text, preview.locator);
  const grid = segments[0]?.type === "grid" ? segments[0] : undefined;
  const repeats = repeatedLineIndices(preview.text, preview.locator);
  const enhanced = !!grid || repeats.size > 0;
  return (
    <div className="evidence-reader">
      <Inspector preview={preview} cells={grid?.cells} />
      {enhanced && (
        <div
          className="evidence-reader-toolbar"
          role="group"
          aria-label="Source presentation"
        >
          <button
            type="button"
            aria-pressed={!raw}
            onClick={() => setRaw(false)}
          >
            Reading view
          </button>
          <button type="button" aria-pressed={raw} onClick={() => setRaw(true)}>
            Exact source
          </button>
        </div>
      )}
      {raw || !enhanced ? (
        <pre className="evidence-exact">{preview.text}</pre>
      ) : grid ? (
        <Grid cells={grid.cells} question={question} answer={answer} />
      ) : (
        <div className="evidence-reading-text">
          <p className="evidence-match-note">
            Identical repeated email lines are collapsed in place. Expand each
            line or open Exact source to inspect the complete excerpt.
          </p>
          {preview.text.split("\n").map((line, index) =>
            repeats.has(index) ? (
              <details key={index}>
                <summary>Repeated source line</summary>
                <span>{line}</span>
              </details>
            ) : (
              <div className="evidence-text-line" key={index}>
                {line || "\u00a0"}
              </div>
            ),
          )}
        </div>
      )}
    </div>
  );
}
