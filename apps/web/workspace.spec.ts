import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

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
  const pendingFilter = page.getByLabel(
    /My documents with unpublished versions/,
  );
  await pendingFilter.check();
  await expect(
    page.getByText("Compare approved versions", { exact: true }),
  ).toHaveCount(0);
  await pendingFilter.uncheck();
  const archive = page.getByText("Search version 1", { exact: true });
  await archive.click();
  await page.getByLabel("Find text in version 1").fill("Construction");
  const past = page.waitForResponse((r) => r.url().endsWith("/search"));
  await button("Find matches").click();
  const response = await past;
  expect(response.status()).toBe(200);
  await expect(page.getByText("Historical publication · v1")).toBeVisible();
  await expect(page.locator("blockquote").first()).toContainText(
    "Construction",
  );
  const denied = await page.request.post(response.url(), {
    headers: { Authorization: "Bearer reader" },
    data: { term: "Construction" },
  });
  expect(denied.status()).toBe(404);
  await button("Refresh").click();
  await expect(page.getByText("Historical publication · v1")).toHaveCount(0);
  await expect(page.locator("blockquote")).toHaveCount(0);
  await page.getByText("Compare approved versions", { exact: true }).click();
  await button("Compare").click();
  await expect(
    page.getByText("No changes in compared text or cells."),
  ).toBeVisible();
  await page.getByLabel("Later version").selectOption({ label: "v1" });
  await expect(button("Compare")).toBeDisabled();
  await expect(
    page.getByText("No changes in compared text or cells."),
  ).toHaveCount(0);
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
  await pendingFilter.check();
  await page.getByText("Review identifiers", { exact: true }).first().click();
  await expect(page.locator(".version details[open] code")).toHaveCount(2);
  await pendingFilter.uncheck();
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

test("password sign-in uses only configured Supabase, then private API admission", async ({
  page,
}) => {
  const origin = "https://abcdefghijklmnopqrst.supabase.co";
  const key = "sb_publishable_" + "x".repeat(24);
  const workspaceUrl = process.env.WORKSPACE_URL!;
  const site = new URL(workspaceUrl).origin;
  let exchanges = 0;
  await page.route("**/v1/auth/browser", async (route) => {
    await route.fulfill({ json: { origin, publishable_key: key } });
  });
  await page.route(
    origin + "/auth/v1/token?grant_type=password",
    async (route) => {
      const headers = {
        "Access-Control-Allow-Origin": site,
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "apikey, content-type",
      };
      if (route.request().method() === "OPTIONS") {
        await route.fulfill({ status: 204, headers });
        return;
      }
      expect(route.request().method()).toBe("POST");
      expect(route.request().headers().apikey).toBe(key);
      expect(route.request().postDataJSON()).toEqual({
        email: "reader@example.invalid",
        password: "fixture-password",
      });
      exchanges++;
      await route.fulfill({
        status: exchanges === 1 ? 401 : 200,
        headers,
        json:
          exchanges === 1
            ? { error: "invalid" }
            : { access_token: "reader", refresh_token: "must-discard" },
      });
    },
  );
  await page.goto(workspaceUrl);
  await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
  await page.screenshot({ path: "../../.veridex/workspace-signin-m27.png" });
  const signIn = async () => {
    await page
      .getByLabel("Email", { exact: true })
      .fill("reader@example.invalid");
    await page.getByLabel("Password", { exact: true }).fill("fixture-password");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
  };
  await signIn();
  await expect(page.getByRole("alert")).toContainText("Invalid");
  const workspace = page.waitForResponse(
    (r) =>
      r.url().endsWith("/v1/workspace") &&
      r.request().headers().authorization === "Bearer reader",
  );
  await signIn();
  expect((await workspace).status()).toBe(200);
  await expect(
    page.getByRole("button", { name: "Sign out", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Upload document" }),
  ).toHaveCount(0);
  expect(
    await page.evaluate(() => [localStorage.length, sessionStorage.length]),
  ).toEqual([0, 0]);
  expect(exchanges).toBe(2);
  await page.reload();
  await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Password", { exact: true })).toHaveValue("");
  // Access-token fallback still enters the real editor workspace. The test
  // exercises the actual ingestion API, not a mocked upload response.
  await page.getByRole("button", { name: "Access token", exact: true }).click();
  await page.getByLabel("Access token", { exact: true }).fill("editor");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("button", { name: "Upload document" }).click();
  await page.getByLabel("Document title").fill("M27 email workflow fixture");
  const attachment = readFileSync(process.env.FIXTURE_PDF!)
    .toString("base64")
    .match(/.{1,76}/g)!
    .join("\r\n");
  const email = [
    "From: synthetic@example.invalid",
    "To: review@example.invalid",
    "Date: Thu, 24 Dec 2026 10:00:00 +0000",
    "Message-ID: <m27-workflow@example.invalid>",
    "Subject: Synthetic email workflow",
    "MIME-Version: 1.0",
    'Content-Type: multipart/mixed; boundary="m27-fixture"',
    "",
    "--m27-fixture",
    "Content-Type: text/plain; charset=utf-8",
    "",
    "Synthetic review fixture. See the attached document.",
    "--m27-fixture",
    'Content-Type: application/pdf; name="table.pdf"',
    'Content-Disposition: attachment; filename="table.pdf"',
    "Content-Transfer-Encoding: base64",
    "",
    attachment,
    "--m27-fixture--",
    "",
  ].join("\r\n");
  await page.getByLabel("File", { exact: true }).setInputFiles({
    name: "m27-workflow.eml",
    mimeType: "message/rfc822",
    buffer: Buffer.from(email),
  });
  await expect(
    page.getByText(/No private material is sent to Groq/),
  ).toBeVisible();
  const consent = page.getByRole("checkbox", {
    name: /I confirm this synthetic file/,
  });
  await expect(consent).not.toBeChecked();
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(consent).toBeVisible();
  await consent.check();
  const registered = page.waitForResponse(
    (r) => r.url().endsWith("/v1/documents") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  expect((await registered).status()).toBe(202);
  await expect(page.getByRole("status")).toContainText(
    "Upload received and quarantined",
  );
  await expect(
    page.getByRole("heading", { name: "M27 email workflow fixture" }),
  ).toBeVisible();
  await expect(
    page.getByText("Awaiting operator review or processing").last(),
  ).toBeVisible();
  await page.screenshot({ path: "../../.veridex/workspace-ingestion-m27.png" });
});
