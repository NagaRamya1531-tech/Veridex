import { expect, test, type Page, type Route } from "@playwright/test";
import {
  displayTitle,
  evidenceSegments,
  matches,
  repeatedLineIndices,
} from "./src/evidence-model";

// A deliberately intercepted presentation fixture, not backend or LLM evidence.
// The inherited M28 owner/CI suite still tests the real isolated authenticated
// API, registry/index, source authorization and the reviewed model boundary.
const workbookTitle = "Capital budget u2022 October revision";
const emailTitle = "Email u00b7 Horizon ventilation inspection";
function cell(
  address: string,
  row: number,
  column: number,
  raw: string,
  extra: Record<string, unknown> = {},
) {
  return JSON.stringify({
    address,
    column,
    column_span: 1,
    headers: [],
    number_format: "General",
    original: raw,
    presence: "value",
    raw,
    row,
    row_span: 1,
    source_type: "s",
    ...extra,
  });
}
const workbook = [
  cell("A1", 1, 1, "Request"),
  cell("B1", 1, 2, "Status"),
  cell("C1", 1, 3, "Amount USD"),
  cell("A2", 2, 1, "CR-017"),
  cell("B2", 2, 2, "Approved"),
  cell("C2", 2, 3, "500000", {
    decimal: "500000",
    original: 500000,
    source_type: "n",
  }),
  cell("D3", 3, 4, "=1+2", {
    presence: "formula",
    formula: "=1+2",
    source_type: "f",
  }),
].join("\n");
const workbookLocator =
  "v2 · " +
  ["A1", "B1", "C1", "A2", "B2", "C2", "D3"]
    .map((address) => "Change Log · " + address)
    .join(" · ");
const email =
  "Subject: Horizon inspection\nLANTERN-905 ventilation inspection is scheduled for November 23, 2026.\nInspection note\nLANTERN-905 ventilation inspection is scheduled for November 23, 2026.\n<svg onload=alert(1)>";
const malformed = cell("A1", 1, 1, "one") + "\n" + cell("A1", 1, 1, "two");

async function install(page: Page) {
  let fail = false;
  const calls: string[] = [];
  await page.route("**/v1/showcase", (route) =>
    route.fulfill({
      json: {
        documents: [
          { title: workbookTitle, version: 2, passages: 1 },
          { title: emailTitle, version: 1, passages: 1 },
          { title: "Note u2022 literal title", version: 1, passages: 1 },
        ],
        passage_count: 3,
        ai_available: false,
      },
    }),
  );
  const doc = (id: string) =>
    id === "workbook"
      ? { id, title: workbookTitle, locator: workbookLocator }
      : id === "email"
        ? {
            id,
            title: emailTitle,
            locator:
              "v1 · Email <synthetic@fixture.invalid> · inspection-note.pdf · Page 1",
          }
        : { id, title: "Note u2022 literal title", locator: "v1 · Sheet · A1" };
  const query = async (route: Route) => {
    const q = route.request().postDataJSON().question as string;
    calls.push(q);
    const id = q.includes("LANTERN")
      ? "email"
      : q.includes("malformed")
        ? "malformed"
        : "workbook";
    await route.fulfill({
      json: {
        status: "answered",
        text:
          id === "workbook"
            ? "CR-017 approved amount: USD 500,000.00"
            : id === "email"
              ? "LANTERN-905 inspection: November 23, 2026."
              : "Fixture response",
        sources: [doc(id)],
      },
    });
  };
  await page.route("**/v1/showcase/answer", query);
  await page.route("**/v1/showcase/query", query);
  await page.route("**/v1/showcase/sources/*", async (route) => {
    expect(route.request().headers().authorization).toBeUndefined();
    if (fail) return route.fulfill({ status: 404, json: {} });
    const id = route.request().url().split("/").at(-1)!;
    await route.fulfill({
      json: {
        ...doc(id),
        text: id === "workbook" ? workbook : id === "email" ? email : malformed,
      },
    });
  });
  return {
    calls,
    deny: () => {
      fail = true;
    },
  };
}

async function ask(page: Page, question: string) {
  await page.getByLabel("Question or keywords").fill(question);
  await page
    .locator(".showcase-search")
    .getByRole("button", { name: "Ask Veridex" })
    .click();
  await expect(page.getByRole("region", { name: "Answer" })).toBeVisible();
  await page.locator(".showcase-citation").first().click();
}

test("workbook cells preserve exact raw coordinates, values, formulas and accessible overflow", async ({
  page,
}) => {
  const fixture = await install(page);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/showcase");
  await expect(page.getByText("Live demo", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "View 3 documents" }).click();
  const library = page.locator(".showcase-library-content");
  const shortcuts = page.getByRole("region", { name: "Search by title" });
  for (const title of [
    "Capital budget • October revision",
    "Email · Horizon ventilation inspection",
    "Note u2022 literal title",
  ]) {
    await expect(library.getByText(title, { exact: true })).toBeVisible();
    await expect(shortcuts.getByText(title, { exact: true })).toBeVisible();
  }
  await page.getByLabel("Filter documents").fill("•");
  await expect(
    library.getByText("Capital budget • October revision", { exact: true }),
  ).toBeVisible();
  await expect(library.getByRole("button")).toHaveCount(1);
  await page
    .getByRole("button", { name: /Capital budget • October revision Version/ })
    .click();
  await expect.poll(() => fixture.calls.at(-1)).toBe(workbookTitle);
  await page.getByRole("button", { name: "Hide documents" }).click();
  await page
    .getByRole("button", { name: "Ask a question", exact: true })
    .click();
  await ask(page, "What is the approved amount for CR-017?");
  const inspector = page.getByRole("complementary", { name: "Source preview" });
  const grid = inspector.getByRole("table", { name: "Source workbook cells" });
  await expect(grid).toBeVisible();
  await expect(grid.getByRole("cell").filter({ hasText: "C2" })).toContainText(
    "500000",
  );
  await expect(grid.locator(".evidence-matched-cell")).toHaveCount(2);
  await expect(grid.locator(".evidence-matched-cell").nth(1)).toContainText(
    "C2",
  );
  await expect(grid.getByRole("cell").filter({ hasText: "D3" })).toContainText(
    "not recalculated",
  );
  await expect(
    grid.getByRole("cell", { name: "D1: not included in this excerpt" }),
  ).toBeVisible();
  await expect(
    inspector.getByText("Capital budget • October revision", { exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "../../.veridex/m30-workbook-desktop.png",
    animations: "disabled",
  });
  await inspector.getByRole("button", { name: "Exact source" }).click();
  expect(await inspector.locator("pre").textContent()).toBe(workbook);
  await inspector.getByRole("button", { name: "Reading view" }).click();
  await expect(grid).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  const dialog = page.getByRole("dialog", { name: "Source preview" });
  await expect(dialog).toBeVisible();
  const scroll = dialog.getByRole("region", {
    name: "Scrollable source cells",
  });
  await scroll.focus();
  await expect(scroll).toBeFocused();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  expect(
    await scroll.evaluate((el) => el.scrollWidth > el.clientWidth),
  ).toBeTruthy();
  await page.screenshot({
    path: "../../.veridex/m30-workbook-mobile.png",
    animations: "disabled",
  });
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  fixture.deny();
  await page.locator(".showcase-citation").first().click();
  await expect(dialog.getByRole("alert")).toContainText("unavailable");
  await expect(dialog.getByRole("table")).toHaveCount(0);
  await expect(dialog.locator("pre")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("email exact repeats expand in place, unsafe markup stays text, source can be restored", async ({
  page,
}) => {
  await install(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/showcase");
  await expect(page.getByText("Live demo", { exact: true })).toBeVisible();
  await ask(page, "When is LANTERN-905 inspection scheduled?");
  const inspector = page.getByRole("complementary", { name: "Source preview" });
  await expect(
    inspector.getByText("Email · Horizon ventilation inspection", {
      exact: true,
    }),
  ).toBeVisible();
  const repeat = inspector.locator("details");
  await expect(repeat).toHaveCount(1);
  await repeat.locator("summary").click();
  await expect(repeat).toContainText("November 23, 2026");
  await expect(
    inspector.getByText("<svg onload=alert(1)>", { exact: true }),
  ).toBeVisible();
  await expect(inspector.locator("svg[onload]")).toHaveCount(0);
  await page.screenshot({
    path: "../../.veridex/m30-email-desktop.png",
    animations: "disabled",
  });
  await inspector.getByRole("button", { name: "Exact source" }).click();
  expect(await inspector.locator("pre").textContent()).toBe(email);
});

test("ambiguous workbook coordinates fail to exact text rather than merging values", async ({
  page,
}) => {
  await install(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/showcase");
  await expect(page.getByText("Live demo", { exact: true })).toBeVisible();
  await ask(page, "malformed fixture");
  const inspector = page.getByRole("complementary", { name: "Source preview" });
  await expect(inspector.locator("pre")).toBeVisible();
  expect(await inspector.locator("pre").textContent()).toBe(malformed);
  await expect(inspector.getByRole("table")).toHaveCount(0);
});

// Runs without a browser. Independent assertions for conservative rendering.
test("evidence model contracts preserve source fidelity and bounded display", () => {
  expect(displayTitle(workbookTitle)).toBe("Capital budget • October revision");
  expect(displayTitle("Real u2022 title")).toBe("Real u2022 title");
  const parsed = evidenceSegments(workbook, workbookLocator)[0];
  expect(parsed.type).toBe("grid");
  if (parsed.type !== "grid") throw new Error("Expected valid source grid");
  const ids = parsed.cells
    .filter((c) =>
      matches(c, "What is the amount for CR-017?", "USD 500,000.00"),
    )
    .map((c) => c.address);
  expect(ids).toEqual(["A2", "C2"]);
  expect(
    parsed.cells
      .filter((c) => matches(c, "CR-017", "USD 500,000.01"))
      .map((c) => c.address),
  ).toEqual(["A2"]);
  expect(
    parsed.cells.filter((c) => matches(c, "", "3")).map((c) => c.address),
  ).toEqual([]);
  for (const [text, locator] of [
    [malformed, "v1 · Sheet · A1 · Sheet · A1"],
    [
      workbook,
      workbookLocator.replace("Change Log · C2", "Different sheet · C2"),
    ],
    [workbook, "v2 · Sheet · A1"],
    [cell("A1", 1, 1, "Merged", { row_span: 2 }), "v1 · Sheet · A1"],
    [cell("A1", 1048577, 1, "Invalid"), "v1 · Sheet · A1"],
    [workbook + "\npartial fragment", workbookLocator],
    ["a".repeat(200001), "v1 · Sheet · A1"],
  ])
    expect(evidenceSegments(text, locator)).toEqual([{ type: "text", text }]);
  expect([
    ...repeatedLineIndices(
      email,
      "v1 · Email <synthetic@fixture.invalid> · Page 1",
    ),
  ]).toEqual([3]);
  expect([...repeatedLineIndices(email, "v1 · Page 1")]).toEqual([]);
});

for (const locator of ["v1 · Page 2", "v3 · Slide 4 · Shape 1", "workbook"]) {
  test("inspect authorized excerpt " + locator, async ({ page }) => {
    await install(page);
    if (locator !== "workbook") {
      await page.route("**/v1/showcase/sources/*", (route) =>
        route.fulfill({
          json: {
            id: "workbook",
            title: workbookTitle,
            locator,
            text: "Heading\nUSD 55\n\nUSD 55",
          },
        }),
      );
    }
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/showcase");
    await ask(page, "CR-017");
    const panel = page.locator(".excerpt-inspector");
    await panel.locator("summary").press("Enter");
    const input = panel.getByRole("searchbox");
    await input.fill("missing");
    await expect(panel.getByRole("status")).toContainText("No matches");
    if (locator === "workbook") {
      await input.fill("d3");
      await expect(panel.locator("code")).toHaveText("=1+2");
    } else {
      await input.fill("2");
      await expect(panel.getByRole("status")).toContainText("No matches");
      await input.fill("usd");
      await expect(panel.getByRole("status")).toContainText("Excerpt line 2");
      await panel.getByRole("button", { name: "Next" }).press("Enter");
      await expect(panel.getByRole("status")).toContainText("Excerpt line 4");
      await expect(panel.getByRole("button", { name: "Next" })).toBeDisabled();
    }
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(375);
  });
}

test("history saves and ratings are local and restore only drafts", async ({
  page,
}) => {
  const fixture = await install(page);
  await page.goto("/showcase");
  const input = page.getByLabel("Question or keywords");
  for (const q of ["CR-017", "second"]) {
    await input.fill(q);
    await page
      .locator(".showcase-search")
      .getByRole("button", { name: "Ask Veridex" })
      .click();
    await expect(page.locator(".research-book summary")).toContainText(
      q === "second" ? "2" : "1",
    );
  }
  const book = page.locator(".research-book");
  await book.locator("summary").click();
  const first = book.getByRole("listitem").last();
  await first.getByRole("button", { name: "Save question" }).click();
  await first.getByRole("button", { name: "Useful" }).click();
  await book.getByRole("button", { name: /Saved only/ }).click();
  await expect(book.getByRole("listitem")).toHaveCount(1);
  await expect(first.getByRole("button", { name: "Useful" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await first.getByRole("button", { name: "Restore draft" }).click();
  await expect(input).toHaveValue("CR-017");
  await expect(page.getByRole("region", { name: "Answer" })).toHaveCount(0);
  expect(fixture.calls).toHaveLength(2);
  await book.getByRole("button", { name: "Clear history and saves" }).click();
  await expect(book).toHaveCount(0);
  await page
    .locator(".showcase-search")
    .getByRole("button", { name: "Ask Veridex" })
    .click();
  await expect(book).toHaveCount(1);
  await page.reload();
  await expect(input).toBeVisible();
  await expect(book).toHaveCount(0);
});

for (const width of [320, 1440]) {
  test("accessible research and evidence at " + width, async ({ page }) => {
    await install(page);
    await page.route("**/v1/showcase", (route) =>
      route.fulfill({
        json: {
          documents: [{ title: workbookTitle, version: 2, passages: 1 }],
          passage_count: 1,
          ai_available: true,
        },
      }),
    );
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/showcase");
    await expect(
      page.getByRole("button", { name: "AI research", exact: true }),
    ).toBeVisible();
    await page.addScriptTag({ path: "node_modules/axe-core/axe.min.js" });
    const violations: string[] = [];
    async function audit(state: string) {
      const issues = await page.evaluate(async () => {
        const result = await (
          window as typeof window & { axe: typeof import("axe-core") }
        ).axe.run(document);
        return result.violations.map((v) => ({
          id: v.id,
          impact: v.impact,
          nodes: v.nodes.map((n) => [n.target, n.failureSummary]),
        }));
      });
      console.log("axe-" + width + "-" + state, JSON.stringify(issues));
      for (const v of issues)
        if (v.impact === "critical" || v.impact === "serious")
          violations.push(state + " " + v.id);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width);
    }
    await audit("home");
    await page
      .getByRole("button", { name: "AI research", exact: true })
      .press("Enter");
    const consent = page.getByRole("checkbox", { name: /fictional corpus/ });
    await consent.press("Space");
    await expect(consent).toBeChecked();
    await audit("consent");
    await page
      .getByRole("button", { name: "Ask a question", exact: true })
      .click();
    await ask(page, "CR-017");
    await expect(page.locator(".excerpt-inspector")).toBeVisible();
    await audit("workbook");
    if (width === 320) await page.keyboard.press("Escape");
    else await page.getByRole("button", { name: "Close preview" }).click();
    await expect(page.locator(".excerpt-inspector")).toHaveCount(0);
    await audit("result");
    expect(violations).toEqual([]);
  });
}

import { appendSample, summary, type Sample } from "./src/monitor";
test("monitoring separates failures, p95 and abstention without bodies", () => {
  const row = {
    elapsed: 5000,
    mode: "answer" as const,
    http: 200,
    status: "answered",
    method: "extractive",
    question: "private",
    trace: "x",
  };
  let values: Sample[] = [];
  for (let i = 0; i < 60; i++)
    values = appendSample(values, { ...row, elapsed: i + 1 });
  expect(values).toHaveLength(50);
  expect(values[0].elapsed).toBe(11);
  expect(JSON.stringify(values)).not.toContain("private");
  expect(values[0]).not.toHaveProperty("trace");
  const quota = appendSample([], {
    ...row,
    method: "unavailable",
    status: "insufficient",
    quota: true,
  });
  expect(summary(quota)).toMatchObject({
    quotas: 1,
    limited: 0,
    failures: 0,
    unavailable: 1,
    abstentions: 1,
  });
  expect(summary(values).p95).toBe(58);
  expect(summary([{ ...row, http: null }]).p95).toBeNull();
  expect(
    summary([
      row,
      { ...row, http: 429 },
      { ...row, status: "request_failed" },
      { ...row, elapsed: 5001, status: "insufficient", method: "unavailable" },
    ]),
  ).toEqual({
    p95: 5001,
    slow: 1,
    limited: 1,
    quotas: 0,
    abstentions: 1,
    failures: 2,
    unavailable: 1,
  });
});
test("session metrics reset clears the latest trace", async ({ page }) => {
  await install(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/showcase");
  await ask(page, "CR-017");
  await page.getByRole("button", { name: "Close preview" }).click();
  await page.getByRole("button", { name: "Quality & traces" }).click();
  const panel = page.getByRole("region", { name: "Session monitoring" });
  await expect(panel).toContainText("Browser p95");
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await panel.getByRole("button", { name: "Reset metrics" }).click();
  await expect(panel).toHaveCount(0);
  await expect(
    page.getByText("Run a question or evidence search", { exact: false }),
  ).toBeVisible();
});
