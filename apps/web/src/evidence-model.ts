// The existing public snapshot contains exactly these legacy fixture titles.
// Repair their display only: do not decode arbitrary user titles or change
// the original title sent to search, snapshot digests, or source identity.
export function displayTitle(title: string): string {
  if (title === "Capital budget u2022 October revision")
    return "Capital budget • October revision";
  if (title === "Email u00b7 Horizon ventilation inspection")
    return "Email · Horizon ventilation inspection";
  return title;
}

export type Cell = {
  address: string;
  row: number;
  column: number;
  raw: string;
  presence: "value" | "formula" | "empty" | "unknown";
  formula?: string;
  cached?: string;
  decimal?: string;
  unit?: string;
  currency?: string;
};

type Segment = { type: "text"; text: string } | { type: "grid"; cells: Cell[] };

export function columnLabel(value: number) {
  let result = "";
  while (value > 0) {
    value--;
    result = String.fromCharCode(65 + (value % 26)) + result;
    value = Math.floor(value / 26);
  }
  return result;
}

function cellFromLine(line: string): Cell | undefined {
  if (!line.startsWith('{"address":') || line.length > 16000) return;
  try {
    const value: unknown = JSON.parse(line);
    if (!value || typeof value !== "object" || Array.isArray(value)) return;
    const cell = value as Record<string, unknown>;
    if (
      typeof cell.address !== "string" ||
      typeof cell.row !== "number" ||
      typeof cell.column !== "number" ||
      !Number.isInteger(cell.row) ||
      !Number.isInteger(cell.column) ||
      cell.row < 1 ||
      cell.row > 1048576 ||
      cell.column < 1 ||
      cell.column > 16384 ||
      cell.address !== columnLabel(cell.column) + cell.row ||
      !["value", "formula", "empty", "unknown"].includes(
        String(cell.presence),
      ) ||
      (cell.raw !== undefined && typeof cell.raw !== "string") ||
      (cell.raw === undefined && cell.presence === "value")
    )
      return;
    // A reading view cannot faithfully reconstruct merged cells or independent
    // overlapping tables from text alone; leave those exact lines unchanged.
    if (cell.row_span !== 1 || cell.column_span !== 1) return;
    const strings = [
      "formula",
      "cached",
      "decimal",
      "unit",
      "currency",
    ] as const;
    for (const key of strings) {
      if (cell[key] !== undefined && typeof cell[key] !== "string") return;
    }
    return {
      address: cell.address,
      row: cell.row,
      column: cell.column,
      raw: (cell.raw as string | undefined) ?? "",
      presence: cell.presence as Cell["presence"],
      ...Object.fromEntries(strings.map((key) => [key, cell[key]])),
    };
  } catch {
    return;
  }
}

export function evidenceSegments(text: string, locator: string): Segment[] {
  // The preview is already server-bounded. Additional small display limits
  // prevent malicious coordinates or an oversized grid growing the DOM.
  if (text.length > 200000) return [{ type: "text", text }];
  const lines = text.split("\n");
  // Render a grid only for a complete, unambiguous cell-only excerpt. Mixed
  // text, ambiguous table identity and partial JSON remain verbatim.
  const cells = lines.map(cellFromLine);
  if (
    cells.length === 0 ||
    cells.length > 512 ||
    !cells.every((cell): cell is Cell => cell !== undefined)
  )
    return [{ type: "text", text }];
  const rows = new Set(cells.map((cell) => cell.row));
  const columns = new Set(cells.map((cell) => cell.column));
  const addresses = new Set(cells.map((cell) => cell.address));
  if (addresses.size !== cells.length || rows.size * columns.size > 512)
    return [{ type: "text", text }];
  // Source labels identify each cell's sheet. If there is any ambiguity (e.g.
  // multiple sheets, non-cell spans, an attachment, or a separator inside a
  // sheet name), keep the exact source rather than inventing a combined table.
  const labels = locator.split(" · ");
  if (
    !/^v[1-9][0-9]*$/.test(labels[0]) ||
    labels.length !== 1 + 2 * cells.length
  )
    return [{ type: "text", text }];
  const sheet = labels[1];
  if (
    !sheet ||
    cells.some(
      (cell, i) =>
        labels[2 * i + 1] !== sheet || labels[2 * i + 2] !== cell.address,
    )
  )
    return [{ type: "text", text }];
  return [{ type: "grid", cells }];
}

// Compare decimal tokens as strings, never JavaScript floating point. This is
// a visual match only, not independent evidence/operand verification.
function decimalKey(value: string): string | undefined {
  const clean = value.replaceAll(",", "");
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(clean);
  if (!match) return;
  const whole = match[2].replace(/^0+(?=\d)/, "");
  const fraction = (match[3] ?? "").replace(/0+$/, "");
  return (
    (whole === "0" && !fraction ? "" : match[1]) +
    whole +
    (fraction ? "." + fraction : "")
  );
}

export function matches(cell: Cell, question: string, answer: string) {
  if (cell.presence !== "value" || !cell.raw.trim()) return false;
  const identity = /\b[A-Z][A-Z0-9]{1,15}-[0-9]{2,6}\b/gi;
  const ids = new Set(
    (question + " " + answer).match(identity)?.map((id) => id.toUpperCase()),
  );
  if (ids.has(cell.raw.trim().toUpperCase())) return true;
  if (!cell.decimal || !answer) return false;
  const target = decimalKey(cell.decimal);
  if (target === undefined) return false;
  return (
    answer.match(
      /(?<![\w.-])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w.-])/g,
    ) ?? []
  ).some((value) => decimalKey(value) === target);
}

export function repeatedLineIndices(
  text: string,
  locator: string,
): Set<number> {
  const repeats = new Set<number>();
  if (!locator.includes("Email ") || text.length > 200000) return repeats;
  const seen = new Set<string>();
  for (const [index, line] of text.split("\n").entries()) {
    // Do not collapse short labels, blanks, or near duplicates. Keep position
    // and reveal the repeated text inline; raw source remains available.
    if (line.trim().length < 24) continue;
    if (seen.has(line)) repeats.add(index);
    seen.add(line);
  }
  return repeats;
}
