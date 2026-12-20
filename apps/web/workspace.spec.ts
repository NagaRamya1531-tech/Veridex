import { expect, test } from "@playwright/test";

test("published PDF, role boundaries, abstention and version history", async ({
  page,
}) => {
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const signIn = async (token: string) => {
    const input = page.getByLabel("Access token");
    await expect(button("Sign in")).toBeEnabled();
    await input.fill(token);
    await expect(input).toHaveValue(token);
    const workspace = page.waitForResponse(
      async (r) =>
        r.url().endsWith("/v1/workspace") &&
        (await r.request().headerValue("authorization")) === "Bearer " + token,
    );
    await button("Sign in").click();
    const response = await workspace;
    expect(response.status()).toBe(token === "invalid" ? 401 : 200);
    if (token !== "invalid") {
      const state = await response.json();
      if (token === "reader")
        expect(state.documents).toEqual(
          expect.arrayContaining([
            expect.objectContaining({
              versions: expect.arrayContaining([
                expect.objectContaining({ active: true }),
              ]),
            }),
          ]),
        );
      await expect(button("Sign out")).toBeVisible();
    }
  };
  await page.goto(process.env.WORKSPACE_URL!);
  await signIn("invalid");
  await expect(page.getByRole("alert")).toContainText("Invalid");
  await signIn("reader");
  await expect(page.getByText("Current", { exact: true })).toBeVisible();
  await expect(button("Upload document")).toHaveCount(0);
  await expect(button("Add version")).toHaveCount(0);
  await page.getByLabel("Question").fill("budget");
  const pending = page.waitForResponse((r) => r.url().endsWith("/v1/query"));
  await button("Find sources").click();
  const source = (await (await pending).json()).sources[0];
  await page
    .getByRole("button", { name: /Canonical.*Page 1/ })
    .first()
    .click();
  await expect(
    page.getByRole("dialog", { name: "Source preview" }),
  ).toContainText(/budget/i);
  await page.keyboard.press("Escape");
  await button("Chat").click();
  await page.getByLabel("Question").fill("Who approved the capital budget?");
  await button("Ask").click();
  await expect(
    page.getByRole("heading", { name: "Insufficient evidence" }),
  ).toBeVisible();
  await button("Sign out").click();
  await page.setViewportSize({ width: 375, height: 812 });
  await signIn("outsider");
  await expect(page.getByText("No documents in this corpus.")).toBeVisible();
  await page.getByLabel("Question").fill("budget");
  await button("Find sources").click();
  await expect(
    page.getByRole("heading", { name: "Insufficient evidence" }),
  ).toBeVisible();
  for (const path of [
    "sources/" + source.id,
    "documents/" + source.id.split(".")[0],
  ]) {
    const response = await page.request.get(
      process.env.WORKSPACE_URL + "/v1/" + path,
      { headers: { Authorization: "Bearer outsider" } },
    );
    expect(response.status()).toBe(404);
  }
  await button("Sign out").click();
  await signIn("editor");
  await button("Retry").click();
  await expect(page.getByText("Retry requested.")).toBeVisible();
  await expect(button("Retry")).toHaveCount(0);
  await button("Add version").click();
  await page
    .getByLabel("File", { exact: true })
    .setInputFiles(process.env.FIXTURE_PDF!);
  await page.evaluate(() => {
    new MutationObserver((_, observer) => {
      if (document.querySelector("progress")) {
        document.body.dataset.progress = "observed";
        observer.disconnect();
      }
    }).observe(document.body, { childList: true, subtree: true });
  });
  await button("Upload").click();
  await expect(page.locator("body")).toHaveAttribute(
    "data-progress",
    "observed",
  );
  await expect(page.getByText("Version 3", { exact: true })).toBeVisible();
  await expect(page.getByText("Version 1", { exact: true })).toBeVisible();
  await button("Upload document").click();
  await page.getByLabel("Document title").fill("Browser fixture");
  await page
    .getByLabel("File", { exact: true })
    .setInputFiles(process.env.FIXTURE_PDF!);
  await button("Upload").click();
  await expect(
    page.getByRole("heading", { name: "Browser fixture" }),
  ).toBeVisible();
  await button("Refresh").click();
  await expect(page.getByText("Current", { exact: true })).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});
