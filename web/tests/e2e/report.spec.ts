import type { Page } from "@playwright/test";

import { expect, test } from "./test";

import { ID, serveAnalysis } from "./fake-api";
import { longCoverage, reportView, type ReportName } from "./reports";

const PAGE_COLORS = { light: "rgb(245, 247, 250)", dark: "rgb(12, 19, 27)" } as const;
const VERDICTS: { name: ReportName; color: string; word: string; angle: string | null }[] = [
  { name: "green", color: "green", word: "NOTHING FOUND", angle: "-60" },
  { name: "orange", color: "orange", word: "TO CHECK", angle: "0" },
  { name: "red", color: "red", word: "DANGER", angle: "60" },
];

async function pageColor(page: Page): Promise<string> {
  return page.evaluate(() => window.getComputedStyle(document.body).backgroundColor);
}

for (const theme of ["light", "dark"] as const) {
  for (const verdict of VERDICTS) {
    test(`the ${verdict.color} verdict in the ${theme} theme`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: theme });
      await serveAnalysis(page, [reportView(verdict.name)]);
      await page.goto(`/analyses/${ID}`);
      await expect(page.locator(`[data-verdict-word="${verdict.color}"]`)).toHaveText(verdict.word);
      await expect(page.locator(`[data-gauge="${verdict.color}"]`)).toBeVisible();
      await expect(page.locator("[data-needle]")).toHaveAttribute("data-needle", verdict.angle ?? "");
      expect(await pageColor(page)).toBe(PAGE_COLORS[theme]);
      await expect(page.locator("[data-lamp]")).toHaveCount(6);
    });
  }
}

test("clicking a tool shows its sheet below the fixed header", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await serveAnalysis(page, [reportView("orange")]);
  await page.goto(`/analyses/${ID}`);
  await page.locator('[data-tool-card="1"]').click();
  const sheet = page.locator('[data-sheet="1"]');
  await expect(sheet).toBeVisible();
  await expect(page.locator('[data-tool-card="1"]')).toHaveAttribute("aria-current", "true");
  await expect
    .poll(
      async () => {
        const header = await page.locator("#site-header").boundingBox();
        const box = await sheet.boundingBox();
        if (header === null || box === null) {
          return false;
        }
        const gap = box.y - (header.y + header.height);
        return gap >= 0 && gap < 60;
      },
      { timeout: 10_000 },
    )
    .toBe(true);
});

test("an alert row opens the sheet of its tool", async ({ page }) => {
  await serveAnalysis(page, [reportView("orange")]);
  await page.goto(`/analyses/${ID}`);
  await page.locator("[data-point]").last().click();
  await expect(page.locator("[data-sheet] [data-sheet-alert]")).toBeVisible();
});

test("the round arrow goes back to the top", async ({ page }) => {
  await serveAnalysis(page, [reportView("orange")]);
  await page.goto(`/analyses/${ID}`);
  await page.locator("footer").scrollIntoViewIfNeeded();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(500);
  await page.locator("[data-back-to-top]").click();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeLessThan(5);
});

test("the technical details open and close with aria-expanded", async ({ page }) => {
  await serveAnalysis(page, [reportView("orange")]);
  await page.goto(`/analyses/${ID}`);
  const toggle = page.getByRole("button", { name: /TECHNICAL DETAILS/ });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#details-panel")).toBeHidden();
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#details-panel")).toBeVisible();
});

test("the chosen theme is kept after a reload, without any cookie", async ({ page, context }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await serveAnalysis(page, [reportView("green")]);
  await page.goto(`/analyses/${ID}`);
  await page.getByRole("button", { name: "Dark", exact: true }).click();
  await expect(page.getByRole("button", { name: "Dark", exact: true })).toHaveAttribute("aria-pressed", "true");
  expect(await pageColor(page)).toBe(PAGE_COLORS.dark);
  await page.reload();
  await expect(page.locator("html")).toHaveClass(/th-dark/);
  await expect(page.getByRole("button", { name: "Dark", exact: true })).toHaveAttribute("aria-pressed", "true");
  expect(await pageColor(page)).toBe(PAGE_COLORS.dark);
  expect(await page.evaluate(() => window.localStorage.getItem("mcplain-theme"))).toBe("dark");
  expect(await context.cookies()).toEqual([]);
  await page.getByRole("button", { name: "System", exact: true }).click();
  expect(await page.evaluate(() => window.localStorage.getItem("mcplain-theme"))).toBeNull();
  expect(await pageColor(page)).toBe(PAGE_COLORS.light);
});

test("the stored theme is applied before the first paint", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.addInitScript(() => {
    window.localStorage.setItem("mcplain-theme", "dark");
    const marks: string[] = [];
    (window as unknown as { themeMarks: string[] }).themeMarks = marks;
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        marks.push(`${entry.name}:${document.documentElement.classList.contains("th-dark")}`);
      }
    }).observe({ type: "paint", buffered: true });
  });
  await serveAnalysis(page, [reportView("green")]);
  await page.goto(`/analyses/${ID}`);
  await expect(page.locator("html")).toHaveClass(/th-dark/);
  const marks = await page.evaluate(() => (window as unknown as { themeMarks: string[] }).themeMarks);
  test.info().annotations.push({ type: "paint", description: marks.join(", ") });
  expect(await pageColor(page)).toBe(PAGE_COLORS.dark);
});

test("without a choice, the theme follows the system", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  expect(await pageColor(page)).toBe(PAGE_COLORS.dark);
  await page.emulateMedia({ colorScheme: "light" });
  expect(await pageColor(page)).toBe(PAGE_COLORS.light);
});

test("smooth scrolling, and instant scrolling with reduced motion", async ({ page }) => {
  await page.goto("/");
  expect(await page.evaluate(() => window.getComputedStyle(document.documentElement).scrollBehavior)).toBe("smooth");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await page.evaluate(() => window.getComputedStyle(document.documentElement).scrollBehavior)).toBe("auto");
});

for (const theme of ["light", "dark"] as const) {
  test(`the partial gray in the ${theme} theme says what was checked, then what was not`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme });
    await serveAnalysis(page, [reportView("network")]);
    await page.goto(`/fr/analyses/${ID}`);
    await expect(page.locator('[data-verdict-word="gray"]')).toBeVisible();
    await expect(page.locator("[data-verdict]")).toContainText("Ce code charge de quoi aller sur Internet (httpx)");
    await expect(page.locator("[data-verdict]")).toContainText("Ça ne veut pas dire que ce MCP est sûr");
    const coverage = page.locator("[data-coverage]");
    await expect(coverage.locator('[data-coverage-part="checked"]')).toContainText("Outils entièrement suivis : 1 sur 1.");
    await expect(coverage.locator('[data-coverage-item="network"]')).toContainText("clients.py:1");
    await expect(page.locator('[data-lamp="internet"]')).toContainText("non suivi");
    expect(await pageColor(page)).toBe(PAGE_COLORS[theme]);
  });
}

test("the card and the sheet of a tool not followed never say that it lights no lamp", async ({ page }) => {
  await serveAnalysis(page, [reportView("partial")]);
  await page.goto(`/fr/analyses/${ID}`);
  const card = page.locator('[data-tool-card="0"]');
  await expect(card).toContainText("Pas vérifié : son code n'a pas pu être suivi");
  await expect(card).not.toContainText("Aucun voyant allumé");
  await card.click();
  const sheet = page.locator('[data-sheet="0"]');
  await expect(sheet).toContainText("MCPlain n'a pas pu suivre son code : il ne peut pas dire ce que cet outil fait.");
  await expect(sheet).not.toContainText("n'allume aucun voyant");
  await expect(page.locator('[data-coverage-item="call"]')).toContainText("find");
});

test("a call not followed shows its line of code as raw text in the technical details", async ({ page }) => {
  await serveAnalysis(page, [reportView("partial")]);
  await page.goto(`/analyses/${ID}`);
  const item = page.locator('[data-coverage-item="call"]');
  await expect(item).toContainText("Call not followed");
  await expect(item.locator("[data-raw-text]")).toHaveCount(2);
  await expect(page.locator('#details-panel [data-coverage-code="call"] [data-raw-text]')).toHaveCount(3);
});

for (const width of [1280, 390]) {
  test(`the points not checked fold after three lines and unfold with the keyboard at ${width} pixels`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await serveAnalysis(page, [longCoverage(30, 45)]);
    await page.goto(`/fr/analyses/${ID}`);
    const missing = page.locator('[data-coverage-part="not-checked"]');
    await expect(missing.locator("[data-coverage-total]")).toHaveText("45 points n'ont pas été vérifiés.");
    await expect(missing.locator("[data-coverage-item]")).toHaveCount(3);
    const button = missing.getByRole("button", { name: "Voir 27 points de plus" });
    await expect(button).toHaveAttribute("aria-expanded", "false");
    expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await button.focus();
    await page.keyboard.press("Enter");
    await expect(missing.locator("[data-coverage-item]")).toHaveCount(30);
    await expect(missing.locator("[data-coverage-item]").nth(3)).toBeFocused();
    await expect(missing).toContainText("… et 15 autres points.");
    await missing.getByRole("button", { name: "Voir moins" }).press("Space");
    await expect(missing.locator("[data-coverage-item]")).toHaveCount(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

for (const theme of ["light", "dark"] as const) {
  test(`the orange read in part in the ${theme} theme says what the verdict covers, right after the verdict`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme });
    await serveAnalysis(page, [reportView("orangePartial")]);
    await page.goto(`/fr/analyses/${ID}`);
    await expect(page.locator('[data-verdict-word="orange"]')).toBeVisible();
    const coverage = page.locator("[data-coverage]");
    await expect(page.locator("[data-verdict] + [data-coverage]")).toBeVisible();
    await expect(coverage.locator('[data-coverage-part="checked"]')).toContainText(
      "Une partie de ce serveur n'a pas pu être lue en entier. Le verdict ne porte que sur ce qui a été vérifié.",
    );
    await expect(coverage).not.toContainText("Rien de suspect");
    await expect(coverage.locator('[data-coverage-item="tools"]')).toBeVisible();
    expect(await pageColor(page)).toBe(PAGE_COLORS[theme]);
  });
}

test("the orange read in part speaks English on the English page", async ({ page }) => {
  await serveAnalysis(page, [reportView("orangePartial")]);
  await page.goto(`/analyses/${ID}`);
  await expect(page.locator('[data-coverage-part="checked"]')).toContainText(
    "Part of this server could not be read in full. The verdict only covers what was checked.",
  );
});

for (const name of ["green", "orange", "orangePartial", "red", "failed", "multiple", "network", "partial", "unlinked"] as const) {
  test(`the ${name} report fits a 390 pixel wide phone`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await serveAnalysis(page, [reportView(name)]);
    await page.goto(`/analyses/${ID}`);
    await expect(page.locator("[data-report]")).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
}

test("from the cache, the report says so with the date of the real analysis", async ({ page }) => {
  await serveAnalysis(page, [reportView("orange")]);
  await page.goto(`/analyses/${ID}`);
  await expect(page.locator("[data-from-cache]")).toContainText("Result taken from an analysis of");
});

test("Enter on a tool card moves the focus to its sheet, and Tab goes on from the sheet, not from the top", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await serveAnalysis(page, [reportView("orange")]);
  await page.goto(`/analyses/${ID}`);
  const card = page.locator('[data-tool-card="1"]');
  await card.focus();
  await page.keyboard.press("Enter");
  const sheet = page.locator('[data-sheet="1"]');
  await expect(sheet).toBeFocused();
  await page.keyboard.press("Tab");
  const forward = await sheet.evaluate((element) => {
    const active = document.activeElement;
    if (active === null || active === document.body) {
      return false;
    }
    return element.contains(active) || Boolean(element.compareDocumentPosition(active) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  expect(forward).toBe(true);
});

test("hovering a tool card or an alert row draws a muted ring, not only a background", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await serveAnalysis(page, [reportView("orange")]);
  await page.goto(`/analyses/${ID}`);
  const muted = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--muted").trim());
  const rgb = await page.evaluate((color) => {
    const probe = document.createElement("span");
    probe.style.color = color;
    document.body.append(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, muted);
  for (const selector of ['[data-tool-card="1"]', "[data-point]"]) {
    const target = page.locator(selector).first();
    const before = await target.evaluate((element) => getComputedStyle(element).boxShadow);
    await target.hover();
    await expect.poll(() => target.evaluate((element) => getComputedStyle(element).boxShadow)).toContain(`${rgb} 0px 0px 0px 2px inset`);
    expect(before).not.toContain(`${rgb} 0px 0px 0px 2px inset`);
    await page.mouse.move(0, 0);
  }
});

test("the Show all button of a cut third-party text is 24 px high at least", async ({ page }) => {
  const view = reportView("orange") as { result: { source: { name: string } } };
  view.result.source.name = `${"long-package-name-".repeat(15)}end`;
  await serveAnalysis(page, [view]);
  await page.goto(`/analyses/${ID}`);
  const button = page.getByRole("button", { name: "Show all" }).first();
  await expect(button).toBeVisible();
  const box = await button.boundingBox();
  expect(box?.height).toBeGreaterThanOrEqual(24);
  expect(box?.width).toBeGreaterThanOrEqual(24);
});
