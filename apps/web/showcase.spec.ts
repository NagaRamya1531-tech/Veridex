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
  await page.goto(url + "/showcase");
  await expect(
    page.getByRole("heading", {
      name: /Find the evidence.*Verify the source/,
    }),
  ).toBeVisible();
  await expect(page.getByText("Live demo", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /View \d+ documents/ }).click();
  await expect(
    page.getByText(/Version \d+ · \d+ passages/).first(),
  ).toBeVisible();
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
  const citation = page.locator(".showcase-citation").first();
  await expect(citation).toBeVisible();
  await citation.click();
  const preview = page.getByRole("dialog", { name: "Source preview" });
  await expect(preview.locator("pre")).toContainText(/budget/i);
  await page.keyboard.press("Escape");
  await expect(preview).not.toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await expect(
    page.getByRole("button", { name: /Verify a budget change/ }),
  ).toBeVisible();
  await page.getByLabel("Question or keywords").fill("budget");
  await page.getByRole("button", { name: "Find evidence" }).click();
  await expect(page.locator(".showcase-citation").first()).toBeVisible();
  await page.locator(".showcase-citation").first().click();
  await expect(preview.locator("pre")).toContainText(/budget/i);
  await page.getByRole("button", { name: "Close preview" }).click();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  expect(calls.length).toBeGreaterThanOrEqual(5);
  expect(errors).toEqual([]);
});
