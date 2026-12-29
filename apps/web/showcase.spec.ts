import { expect, test } from "@playwright/test";

test("anonymous evidence search, verified preview, responsive and private boundary", async ({
  page,
}) => {
  const url = process.env.SHOWCASE_URL!;
  expect(url).toBeTruthy();
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const calls: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/v1/showcase")) {
      expect(request.headers().authorization).toBeUndefined();
      calls.push(request.url());
    }
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(url + "/showcase");
  await expect(
    page.getByRole("heading", {
      name: /Ask your documents.*Verify every answer/,
    }),
  ).toBeVisible();
  await expect(page.getByText("Live demo", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("complementary", { name: "Source preview" }),
  ).toBeVisible();
  await page.screenshot({ path: "../../.veridex/showcase-desktop.png" });

  await page.getByRole("button", { name: /View \d+ documents/ }).click();
  await expect(
    page.getByText(/Version \d+ · \d+ passages/).first(),
  ).toBeVisible();
  const libraryFilter = page.getByLabel("Filter documents");
  const initialCalls = calls.length;
  await libraryFilter.fill("!nonexistent-document!");
  await expect(page.getByText("No matching documents.")).toBeVisible();
  await libraryFilter.clear();
  await expect(
    page.getByText(/Version \d+ · \d+ passages/).first(),
  ).toBeVisible();
  expect(calls.length).toBe(initialCalls);
  await page.getByRole("button", { name: "Hide documents" }).click();
  await page
    .getByRole("button", { name: "Search evidence", exact: true })
    .click();

  expect(
    await page.request.get(url + "/v1/workspace").then((r) => r.status()),
  ).toBe(401);
  expect(
    await page.request
      .post(url + "/v1/showcase/query", {
        data: { question: "budget", mode: "chat" },
      })
      .then((r) => r.status()),
  ).toBe(422);
  await page.getByLabel("Question or keywords").fill("budget");
  await page.getByRole("button", { name: "Find evidence" }).click();
  await expect(page.getByText(/Live results for/)).toBeVisible();
  expect(
    await page.locator(".showcase-results").evaluate((results) => {
      const examples = document.querySelector(".showcase-examples");
      return (
        !!examples &&
        results.getBoundingClientRect().top <
          examples.getBoundingClientRect().top
      );
    }),
  ).toBeTruthy();
  const citation = page.locator(".showcase-citation").first();
  await expect(citation).toBeVisible();
  await citation.click();
  const desktopPreview = page.getByRole("complementary", {
    name: "Source preview",
  });
  await expect(desktopPreview.locator("pre")).toContainText(/budget/i);
  await expect(citation).toHaveAttribute("aria-pressed", "true");
  await expect(
    page.getByRole("dialog", { name: "Source preview" }),
  ).toHaveCount(0);
  await expect(
    desktopPreview.getByText("Verified current source"),
  ).toBeVisible();
  await page.screenshot({ path: "../../.veridex/showcase-evidence.png" });
  await desktopPreview.getByRole("button", { name: "Close preview" }).click();
  await expect(desktopPreview.locator("pre")).toHaveCount(0);
  await expect(citation).toHaveAttribute("aria-pressed", "false");

  // On compact widths the same exact preview is a native modal, not an
  // invisible desktop panel; check horizontal geometry and keyboard dismissal.
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await expect(
    page.getByRole("button", { name: /Verify a budget change/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Open navigation" }).click();
  const nav = page.getByRole("dialog", { name: "Workspace navigation" });
  await expect(nav).toBeVisible();
  await expect(
    nav.getByRole("button", { name: "Close navigation" }),
  ).toBeFocused();
  await nav.getByRole("button", { name: /View \d+ documents/ }).click();
  await expect(
    nav.getByText(/Version \d+ · \d+ passages/).first(),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(nav).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Open navigation" }),
  ).toBeFocused();
  await expect(page.locator(".showcase-sidebar")).not.toBeVisible();
  await page.screenshot({
    path: "../../.veridex/showcase-mobile.png",
    animations: "disabled",
  });

  await page.getByLabel("Question or keywords").fill("budget");
  await page.getByRole("button", { name: "Find evidence" }).click();
  await expect(page.locator(".showcase-citation").first()).toBeVisible();
  await page.locator(".showcase-citation").first().click();
  const preview = page.getByRole("dialog", { name: "Source preview" });
  await expect(preview.locator("pre")).toContainText(/budget/i);
  expect((await preview.boundingBox())!.width).toBeLessThanOrEqual(375);
  await page.screenshot({
    path: "../../.veridex/showcase-mobile-evidence.png",
  });
  await page.keyboard.press("Escape");
  await expect(preview).not.toBeVisible();
  await page.locator(".showcase-citation").first().click();
  await expect(preview.locator("pre")).toContainText(/budget/i);
  await preview.getByRole("button", { name: "Close preview" }).click();
  await expect(preview).not.toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  expect(calls.length).toBeGreaterThanOrEqual(6);

  // Real uploaded PDF through extraction, index, authorized scope and response.
  await page
    .getByRole("button", { name: "Ask a question", exact: true })
    .click();
  await page.getByLabel("Question or keywords").fill("When is MS-123 due?");
  await page
    .locator(".showcase-search")
    .getByRole("button", { name: "Ask Veridex" })
    .click();
  const answer = page.getByRole("region", { name: "Answer" });
  await expect(
    answer.getByRole("heading", { name: "Verified answer" }),
  ).toBeVisible();
  await expect(answer).toContainText("December 31, 2026");
  await page.locator(".showcase-citation").first().click();
  await expect(preview.locator("pre")).toContainText(
    "MS-123 Project handover is due December 31, 2026.",
  );
  await preview.getByRole("button", { name: "Close preview" }).click();
  await page.screenshot({ path: "../../.veridex/showcase-answer-mobile.png" });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: "../../.veridex/showcase-answer-desktop.png" });
  await page.getByLabel("Question or keywords").fill("When is MS-999 due?");
  await page
    .locator(".showcase-search")
    .getByRole("button", { name: "Ask Veridex" })
    .click();
  await expect(
    answer.getByRole("heading", { name: "Insufficient evidence" }),
  ).toBeVisible();
  await expect(page.locator(".showcase-citation")).toHaveCount(0);

  expect(errors).toEqual([]);
});

test("explicit reconnect and retry preserve evidence and request scope", async ({
  page,
}) => {
  const url = process.env.SHOWCASE_URL!;
  let overviewFailed = false;
  let queryFailed = false;
  let sourceFailed = false;
  // Inject one transport failure at each UI boundary; subsequent requests
  // continue to the real isolated API, never mocked evidence.
  await page.route("**/v1/showcase", async (route) => {
    if (!overviewFailed) {
      overviewFailed = true;
      await route.fulfill({ status: 503, body: "{}" });
    } else await route.continue();
  });
  await page.route("**/v1/showcase/query", async (route) => {
    expect(route.request().postDataJSON()).toEqual({ question: "budget" });
    expect(route.request().headers().authorization).toBeUndefined();
    if (!queryFailed) {
      queryFailed = true;
      await route.fulfill({ status: 429, body: "{}" });
    } else await route.continue();
  });
  await page.route("**/v1/showcase/sources/*", async (route) => {
    expect(route.request().headers().authorization).toBeUndefined();
    if (!sourceFailed) {
      sourceFailed = true;
      await route.fulfill({ status: 404, body: "{}" });
    } else await route.continue();
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(url + "/showcase");
  await expect(page.getByRole("button", { name: "Reconnect" })).toBeVisible();
  await expect(
    page
      .locator(".showcase-search")
      .getByRole("button", { name: "Ask Veridex" }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Reconnect" }).click();
  await expect(page.getByText("Live demo", { exact: true })).toBeVisible();
  await page
    .getByRole("button", { name: "Search evidence", exact: true })
    .click();
  await page.getByLabel("Question or keywords").fill("budget");
  await page.getByRole("button", { name: "Find evidence" }).click();
  await expect(page.getByRole("alert")).toContainText("request limit");
  await page.getByRole("button", { name: "Retry search" }).click();
  await expect(page.getByText(/Live results for/)).toBeVisible();
  await page.locator(".showcase-citation").first().click();
  const preview = page.getByRole("complementary", { name: "Source preview" });
  await expect(preview.getByRole("alert")).toContainText("unavailable");
  await expect(preview.locator("pre")).toHaveCount(0);
  await preview.getByRole("button", { name: "Retry source" }).click();
  await expect(preview.locator("pre")).toContainText(/budget/i);
  expect(overviewFailed && queryFailed && sourceFailed).toBeTruthy();
});

test("AI research requires consent, releases exact current evidence and works on mobile", async ({
  page,
}) => {
  const url = process.env.SHOWCASE_URL!;
  let calls = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/v1/showcase/generate")) {
      calls++;
      expect(request.postDataJSON()).toEqual({
        question: "What event is listed in the handover record?",
        synthetic_only: true,
      });
      expect(request.headers().authorization).toBeUndefined();
    }
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(url + "/showcase");
  await page.getByRole("button", { name: "AI research", exact: true }).click();
  await page
    .getByLabel("Question or keywords")
    .fill("What event is listed in the handover record?");
  const ask = page.getByRole("button", { name: "Ask AI", exact: true });
  await expect(ask).toBeDisabled();
  expect(calls).toBe(0);
  await page.getByRole("checkbox", { name: /fictional corpus/ }).check();
  await ask.click();
  const answer = page.getByRole("region", { name: "Answer" });
  await expect(
    answer.getByRole("heading", { name: "AI-selected answer" }),
  ).toBeVisible();
  await expect(answer).toContainText(
    "MS-123 Project handover is due December 31, 2026.",
  );
  expect(calls).toBe(1);
  await answer.getByRole("button", { name: /Verify claim 1/ }).click();
  const desktopPreview = page.getByRole("complementary", {
    name: "Source preview",
  });
  await expect(desktopPreview.locator("pre")).toContainText(
    "MS-123 Project handover is due December 31, 2026.",
  );
  await page.screenshot({ path: "../../.veridex/showcase-ai-desktop.png" });
  await desktopPreview.getByRole("button", { name: "Close preview" }).click();
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(answer).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await page.screenshot({ path: "../../.veridex/showcase-ai-mobile.png" });
  await page.locator(".showcase-citation").first().click();
  const preview = page.getByRole("dialog", { name: "Source preview" });
  await expect(preview.locator("pre")).toContainText(
    "MS-123 Project handover is due December 31, 2026.",
  );
  await page.keyboard.press("Escape");
  await page
    .getByRole("button", { name: "Ask a question", exact: true })
    .click();
  await page.getByRole("button", { name: "AI research", exact: true }).click();
  await expect(ask).toBeDisabled();
});

test("quality view separates frozen evidence from the current request trace", async ({
  page,
}) => {
  const url = process.env.SHOWCASE_URL!;
  expect(url).toBeTruthy();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(url + "/showcase");
  await expect(page.getByText("Live demo", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Quality & traces" }).click();
  const quality = page.getByRole("main", { name: "Engineering evidence" });
  await expect(
    quality.getByText("Run a question or evidence search", { exact: false }),
  ).toBeVisible();
  await expect(quality.getByText("Historical", { exact: true })).toBeVisible();
  await expect(quality.getByText("24/24", { exact: true })).toBeVisible();
  await expect(quality.getByText("12/12", { exact: true })).toBeVisible();
  await expect(quality.getByText("5/5", { exact: true })).toBeVisible();
  await quality.getByRole("button", { name: "Back to research" }).click();
  await page
    .getByRole("button", { name: "Search evidence", exact: true })
    .click();
  await page.getByLabel("Question or keywords").fill("budget");
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith("/v1/showcase/query") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Find evidence" }).click();
  const trace = (await response).headers()["x-trace-id"];
  expect(trace).toMatch(/^[0-9a-f-]{36}$/);
  await expect(page.getByText(/Live results for/)).toBeVisible();
  await page.getByRole("button", { name: "Quality & traces" }).click();
  await expect(quality.getByText(trace, { exact: true })).toBeVisible();
  await expect(
    quality.getByText("retrieval only", { exact: true }),
  ).toBeVisible();
  await expect(quality.getByText("budget", { exact: true })).toHaveCount(0);
  await page.screenshot({
    path: "../../.veridex/showcase-quality-desktop.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await expect(quality.getByText(trace, { exact: true })).toBeVisible();
  await page.screenshot({
    path: "../../.veridex/showcase-quality-mobile.png",
    fullPage: true,
  });
  await quality.getByRole("button", { name: "Back to research" }).click();
  await expect(page.getByText(/Live results for/)).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("button", { name: "Quality & traces" }).click();
  await expect(
    quality.getByText("Run a question or evidence search", { exact: false }),
  ).toBeVisible();
  await expect(quality.getByText(trace, { exact: true })).toHaveCount(0);
});

test("document shortcuts search only public records and keep AI opt-in", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1366, height: 850 });
  const base = process.env.SHOWCASE_URL!;
  const dispatched: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST")
      dispatched.push(new URL(request.url()).pathname);
  });
  const overview = page.waitForResponse(
    (response) => response.url() === base + "/v1/showcase",
  );
  await page.goto(base + "/showcase");
  const files = page.getByRole("region", { name: "Search by title" });
  const first = files.getByRole("button").first();
  await expect(first).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Ask a question", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  const title = (await (await overview).json()).documents[0].title;
  const request = page.waitForRequest((req) =>
    req.url().endsWith("/v1/showcase/query"),
  );
  await first.focus();
  await page.keyboard.press("Enter");
  expect((await request).postDataJSON()).toEqual({ question: title });
  const response = await (await request).response();
  expect(response?.status()).toBe(200);
  const count = (await response!.json()).sources.length;
  await expect(
    page.getByText(
      count ? /Live results for/ : "No matching evidence was returned.",
    ),
  ).toBeVisible();

  expect(dispatched).toEqual(["/v1/showcase/query"]);
  for (const width of [1100, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 812 });
    if (width < 1100) await expect(files).toBeHidden();
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
      .toBeLessThanOrEqual(width);
  }
});

test("hybrid evidence search is explicitly selected", async ({ page }) => {
  await page.goto(process.env.SHOWCASE_URL! + "/showcase");
  await page
    .getByRole("button", { name: "Search evidence", exact: true })
    .click();
  const option = page.getByRole("checkbox", { name: /Try hybrid search/ });
  await expect(option).not.toBeChecked();
  await option.check();
  await page.getByLabel("Question or keywords").fill("budget");
  const pending = page.waitForResponse((r) =>
    r.url().endsWith("/v1/showcase/query"),
  );
  await page.getByRole("button", { name: "Find evidence" }).click();
  const response = await pending;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toEqual({
    question: "budget",
    ranking: "hybrid",
  });
  await expect(page.locator(".showcase-citation").first()).toBeVisible();
});

import { expand, subject } from "./src/follow-up";

test("follow-up expansion never overrides explicit constraints", () => {
  const budget = subject("PRJ-001 2026-Q3 remaining USD 1.00");
  expect(expand(budget, "What if we spend another $500,000?")).toBe(
    "What if we spend another $500,000 for PRJ-001 in 2026-Q3?",
  );
  expect(expand(budget, "What percentage remains in Q2?")).toBeUndefined();
  expect(
    expand(subject("CTR-044 supplier: Acme"), "What notice does it require?"),
  ).toBe("What notice does CTR-044 require?");
  expect(expand("CTR-044", "Who supplies CTR-123?")).toBeUndefined();
  expect(expand(undefined, "When was it approved?")).toBeUndefined();
});

test("follow-up sends one visible question and forgets unavailable evidence", async ({
  page,
}) => {
  const sent: unknown[] = [];
  await page.route("**/v1/showcase", (route) =>
    route.fulfill({
      json: {
        documents: [{ title: "Change log", version: 1, passages: 1 }],
        passage_count: 1,
        ai_available: true,
      },
    }),
  );
  await page.route("**/v1/showcase/answer", async (route) => {
    sent.push(route.request().postDataJSON());
    await route.fulfill({
      json:
        sent.length === 1
          ? {
              status: "answered",
              text: "CR-017 approved amount: USD 20.00",
              sources: [
                {
                  id: "a",
                  title: "Change log",
                  excerpt: "Approved",
                  locator: "A1",
                  ordinal: 1,
                },
              ],
            }
          : { status: "insufficient", text: "No evidence", sources: [] },
    });
  });
  await page.goto(process.env.SHOWCASE_URL! + "/showcase");
  await page
    .getByRole("button", { name: "Ask a question", exact: true })
    .click();
  const input = page.getByLabel("Question or keywords");
  await input.fill("What is the approved amount for CR-017?");
  const ask = page
    .locator(".showcase-search")
    .getByRole("button", { name: "Ask Veridex" });
  await ask.click();
  await page.getByRole("button", { name: "Try a follow-up" }).click();
  await expect(
    page.getByText("Will ask “When was CR-017 approved?”"),
  ).toBeVisible();
  await ask.click();
  await expect(
    page.getByText("Insufficient evidence", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Clear context" })).toHaveCount(
    0,
  );
  expect(sent[1]).toEqual({ question: "When was CR-017 approved?" });
});

test("a missed question reaches Groq only after explicit review", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const calls: unknown[] = [];
  await page.route("**/v1/showcase", (route) =>
    route.fulfill({
      json: {
        documents: [{ title: "Agreement", version: 1, passages: 1 }],
        passage_count: 1,
        ai_available: true,
      },
    }),
  );
  for (const path of ["answer", "generate", "query"]) {
    await page.route("**/v1/showcase/" + path, (route) => {
      calls.push(route.request().postDataJSON());
      return route.fulfill({
        json: {
          status: path === "query" ? "retrieval_only" : "insufficient",
          text: "No evidence",
          sources: [],
          ...(path === "generate"
            ? { method: "unavailable", reason: "quota" }
            : {}),
        },
      });
    });
  }
  await page.goto(process.env.SHOWCASE_URL! + "/showcase");
  const q = "When is the inspection?";
  const input = page.getByLabel("Question or keywords");
  await input.fill(q);
  await page.getByRole("button", { name: "Ask Veridex" }).click();
  const review = page.getByRole("button", { name: "Review for AI research" });
  await expect(review).toBeVisible();
  await input.fill("changed");
  await expect(review).toBeDisabled();
  await input.fill(q);
  await review.click();
  await expect(input).toHaveValue(q);
  const ask = page.getByRole("button", { name: "Ask AI", exact: true });
  await expect(ask).toBeDisabled();
  expect(calls).toEqual([{ question: q }]);
  const consent = page.getByRole("checkbox", { name: /fictional corpus/ });
  await consent.check();
  await ask.click();
  await expect(
    page.getByText(/allowance is temporarily exhausted/),
  ).toBeVisible();
  await expect(consent).not.toBeChecked();
  expect(calls[1]).toEqual({ question: q, synthetic_only: true });
  await page.getByRole("button", { name: "Search related evidence" }).click();
  await review.click();
  await expect(ask).toBeDisabled();
  expect(calls).toHaveLength(3);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
});
