import { expect, test as base, type BrowserContext, type Page } from "@playwright/test";

export { expect };
export type { Page };

const UMAMI_SEND = "/umami/api/send";

type StackFixtures = {
  tracking: boolean;
  otherPage: Page;
};

function watchVisits(context: BrowserContext): string[] {
  const sent: string[] = [];
  context.on("request", (request) => {
    if (new URL(request.url()).pathname === UMAMI_SEND) {
      sent.push(request.url());
    }
  });
  return sent;
}

async function doNotTrack(context: BrowserContext): Promise<void> {
  await context.setExtraHTTPHeaders({ DNT: "1" });
  await context.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "doNotTrack", { configurable: true, get: () => "1" });
  });
}

export const test = base.extend<StackFixtures>({
  tracking: [false, { option: true }],
  context: async ({ context, tracking }, provide) => {
    const sent = watchVisits(context);
    if (!tracking) {
      await doNotTrack(context);
    }
    await provide(context);
    if (!tracking) {
      expect(sent, "a page sent a visit to Umami despite Do Not Track").toEqual([]);
    }
  },
  otherPage: async ({ browser }, provide) => {
    const context = await browser.newContext();
    const sent = watchVisits(context);
    await doNotTrack(context);
    await provide(await context.newPage());
    await context.close();
    expect(sent, "a page sent a visit to Umami despite Do Not Track").toEqual([]);
  },
});
