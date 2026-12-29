import { test, expect } from "@playwright/test";
test("Meridian current evidence, isolation, trials and approval", async ({
  page,
}) => {
  test.setTimeout(120000);
  const url = process.env.DEMO_URL!;
  const button = (name: string | RegExp) =>
    page.getByRole("button", { name, exact: typeof name === "string" });
  await page.goto(url + "/demo");
  await expect(page.getByText("11", { exact: true }).first()).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Current evidence" }),
  ).toBeVisible();
  await expect(button("Start research")).toBeVisible();
  await button("Budget utilization").click();
  await expect(page.getByLabel("Question")).toHaveValue(
    "What percentage of the approved budget has been used?",
  );
  await button("Overview").click();
  await page.locator(".recent-link").first().click();
  await expect(page.getByLabel("Filter documents")).not.toHaveValue("");
  await expect(page.locator(".doc").first()).toBeVisible();
  await button("Clear filter").click();
  await button("Overview").click();
  await button("Ask Veridex").focus();
  await page.keyboard.press("Enter");
  const evidence = page.getByRole("region", { name: "Evidence sources" });
  await expect(evidence).toContainText("Sources will appear after a query.");
  for (const [q, a] of [
    [/contract ceiling/, "900,000.00"],
    [/remaining budget/, "1800000.00"],
    [/percentage/, "64.00%"],
    [/total for invoice/, "Conflicting evidence"],
    [/support this claim/, "Insufficient evidence"],
    [/document version/, "v2"],
  ] as const) {
    await button(q).click();
    await button("Ask").click();
    await expect(page.locator(".answer-panel")).toContainText(a);
  }
  await expect(evidence.locator(".citation").first()).toBeVisible();
  await button(/supplier agreement.*v2/)
    .first()
    .click();
  await expect(page.getByRole("dialog")).toContainText("900,000");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await page.getByLabel("Question").fill("New question");
  await expect(evidence.locator(".citation")).toHaveCount(0);
  await expect(evidence).toContainText("Sources will appear after a query.");
  await button("Search").click();
  await page.getByLabel("Question").fill("LANTERN-905");
  await button("Find sources").click();
  await evidence
    .getByRole("button", { name: /inspection-note.pdf/ })
    .first()
    .click();
  await expect(page.getByRole("dialog")).toContainText("November 23, 2026");
  await page.keyboard.press("Escape");
  await button("Document library").click();
  const filter = page.getByLabel("Filter documents");
  await filter.fill("ZZZ no document match ZZZ");
  await expect(page.getByText("No matching documents.")).toBeVisible();
  await expect(page.locator(".doc")).toHaveCount(0);
  await button("Clear filter").click();
  await expect(page.locator(".doc").first()).toBeVisible();
  await expect(button("Upload document")).toHaveCount(0);
  const version = await page.request
    .get(url + "/v1/workspace", { headers: { Authorization: "Bearer reader" } })
    .then((r) => r.json())
    .then((w) => w.documents[0].versions[0].id);
  expect(
    (
      await page.request.post(url + "/v1/demo/approve/" + version, {
        headers: { Authorization: "Bearer reader" },
      })
    ).status(),
  ).toBe(404);
  await button("Evaluation results").click();
  await expect(page.getByRole("table")).toContainText("0.5625");
  await button("Retrieval experiments").click();
  await expect(page.getByLabel("Recorded trial").locator("option")).toHaveCount(
    112,
  );
  await page.setViewportSize({ width: 375, height: 812 });
  const role = page.getByLabel("Demo role");
  await role.selectOption("outsider");
  await expect(page.getByText("No documents in this corpus.")).toBeVisible();
  await expect(page.locator(".citation")).toHaveCount(0);
  await button("Ask Veridex").click();
  await expect(
    page.getByRole("region", { name: "Evidence sources" }),
  ).toContainText("Sources will appear after a query.");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await role.selectOption("owner");
  await button("Processing and jobs").click();
  await expect(page.getByText("Version 2", { exact: true })).toBeVisible();
  await button("Upload document").click();
  await page.getByLabel("Document title").fill("Schedule review");
  await page
    .getByLabel("File", { exact: true })
    .setInputFiles(process.env.DEMO_FILE!);
  await page
    .getByRole("checkbox", { name: /I confirm this synthetic file/ })
    .check();
  await button("Upload").click();
  await expect(page.getByRole("status")).toContainText("Upload received");
  const doc = page.locator(".doc").filter({ hasText: "Schedule review" });
  await expect(async () => {
    await button("Refresh").click();
    await expect(doc).toContainText("Awaiting approval", { timeout: 1000 });
  }).toPass({ timeout: 30000 });
  await doc.getByRole("button", { name: "Approve as owner" }).click();
  await expect(async () => {
    await button("Refresh").click();
    await expect(doc).toContainText("Indexed", { timeout: 1000 });
  }).toPass({ timeout: 30000 });
  await page.screenshot({ path: "../../.veridex/mobile.png" });
  await page.setViewportSize({ width: 1440, height: 900 });
  await button("Overview").click();
  await page.screenshot({ path: "../../.veridex/overview.png" });
});
