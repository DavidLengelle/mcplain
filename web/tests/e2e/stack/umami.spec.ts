import { expect, test } from "./fixtures";
import { psql, umamiSql } from "./helpers";

const SETTLE_MS = 3000;

test.use({ tracking: true });

function count(statement: string): number {
  return Number.parseInt(umamiSql(statement), 10);
}

test.beforeEach(async ({ request }) => {
  const script = await request.get("/umami/script.js");
  expect(script.status(), "the throwaway stack sets Umami up before the tests").toBe(200);
});

test.describe("with Do Not Track, as in every other stack test", () => {
  test.use({ tracking: false });

  test("the script of Umami loads and sends no visit", async ({ page }) => {
    const sent: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).pathname === "/umami/api/send") {
        sent.push(request.url());
      }
    });
    const script = page.waitForResponse((response) => new URL(response.url()).pathname === "/umami/script.js");
    await page.goto("/fr");
    expect((await script).status()).toBe(200);
    expect(await page.evaluate(() => navigator.doNotTrack)).toBe("1");
    await page.waitForTimeout(SETTLE_MS);
    expect(sent).toEqual([]);
  });
});

test("the real Umami counts a report with its path cleaned, and nothing from the admin page, without cookie nor storage", async ({ page, context }) => {
  const analysis = psql("SELECT id FROM analyses WHERE state = 'done' ORDER BY created_at DESC LIMIT 1;").trim();
  test.skip(analysis === "", "no finished analysis on this stack");
  const since = umamiSql("SELECT now()::text;");
  const answers: number[] = [];
  page.on("response", (response) => {
    if (new URL(response.url()).pathname === "/umami/api/send") {
      answers.push(response.status());
    }
  });
  await page.goto(`/fr/analyses/${analysis}?from=a-secret-link`);
  await expect(page.locator("[data-report]")).toBeVisible({ timeout: 60_000 });
  await expect
    .poll(() => count(`SELECT count(*) FROM website_event WHERE created_at >= '${since}' AND url_path = '/fr/analyses/[id]';`), { timeout: 20_000 })
    .toBe(1);
  expect(count(`SELECT count(*) FROM website_event WHERE created_at >= '${since}' AND (url_path LIKE '%${analysis}%' OR url_query <> '' OR coalesce(referrer_path, '') LIKE '%${analysis}%');`)).toBe(0);
  await page.goto("/fr/admin");
  await page.goto("/account");
  await page.waitForTimeout(SETTLE_MS);
  expect(count(`SELECT count(*) FROM website_event WHERE created_at >= '${since}' AND (url_path LIKE '%admin%' OR url_path LIKE '%account%');`)).toBe(0);
  expect(answers).toEqual([200]);
  const cookies = (await context.cookies()).map((cookie) => cookie.name);
  expect(cookies.filter((name) => name !== "NEXT_LOCALE")).toEqual([]);
  expect(cookies.filter((name) => name.toLowerCase().includes("umami"))).toEqual([]);
  expect(await page.evaluate(() => [window.localStorage.length, window.sessionStorage.length])).toEqual([0, 0]);
});

test("the dashboard of Umami is never reached through the website", async ({ request }) => {
  for (const path of ["/umami", "/umami/login", "/umami/api/auth/login", "/umami/api/websites", "/umami/api/me", "/umami/api/heartbeat"]) {
    expect((await request.get(path)).status(), path).toBe(404);
    expect((await request.post(path, { data: { username: "admin", password: "umami" } })).status(), path).toBe(404);
  }
});
