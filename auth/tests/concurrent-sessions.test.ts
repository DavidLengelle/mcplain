import { setTimeout as wait } from "node:timers/promises";

import { memoryAdapter } from "better-auth/adapters/memory";
import { describe, expect, it } from "vitest";

import { createAuth } from "../src/auth.ts";
import { LIMITER_IP_HEADER } from "../src/client-ip.ts";
import { internalRoutes, SESSION_ROUTE } from "../src/internal.ts";
import type { Mail } from "../src/outbox.ts";
import type { Settings } from "../src/settings.ts";

const ORIGIN = "http://localhost:3010";
const PASSWORD = "a long enough password";
const ROUNDS = 100;
const DELAYS_MILLISECONDS = [0, 3, 1, 5, 2];
const SETTINGS: Settings = {
  databaseUrl: "postgres://unused",
  secret: "test only secret, never a real one, 0123456789",
  publicUrl: ORIGIN,
  apiUrl: "http://api:8000",
  trustedProxyHops: 1,
  port: 3100,
  internalPeers: ["api"],
};

type Row = Record<string, unknown>;
type Account = { id: string; cookie: string };

let calls = 0;
let signUps = 0;

function slowAdapter(tables: Record<string, Row[]>): ReturnType<typeof memoryAdapter> {
  const create = memoryAdapter(tables);
  return (options) => {
    const adapter = create(options);
    const pause = async (): Promise<void> => {
      calls += 1;
      await wait(DELAYS_MILLISECONDS[calls % DELAYS_MILLISECONDS.length]);
    };
    const findOne: typeof adapter.findOne = async (query) => {
      await pause();
      return adapter.findOne(query);
    };
    const findMany: typeof adapter.findMany = async (query) => {
      await pause();
      return adapter.findMany(query);
    };
    return { ...adapter, findOne, findMany };
  };
}

function headersOf(index: number, cookie: string): Record<string, string> {
  const headers: Record<string, string> = { Origin: ORIGIN, "x-altcha": "PAYLOAD", [LIMITER_IP_HEADER]: `198.51.100.${index % 250}` };
  if (cookie !== "") {
    headers.Cookie = cookie;
  }
  return headers;
}

async function setup() {
  const tables = { user: [] as Row[], session: [] as Row[], account: [] as Row[], verification: [] as Row[], twoFactor: [] as Row[] };
  const mails: Mail[] = [];
  const auth = createAuth(SETTINGS, { database: slowAdapter(tables), guard: async () => ({ ok: true }), deposit: async (mail) => void mails.push(mail), erase: async () => true });
  const signUp = async (email: string): Promise<Account> => {
    signUps += 1;
    const headers = { ...headersOf(signUps, ""), "Content-Type": "application/json" };
    await auth.handler(new Request(`${ORIGIN}/api/auth/sign-up/email`, { method: "POST", headers, body: JSON.stringify({ email, password: PASSWORD, name: "" }) }));
    const link = mails.filter((mail) => mail.recipient === email).at(-1)?.link ?? "";
    const verified = await auth.handler(new Request(link, { headers: { Origin: ORIGIN } }));
    const cookie = verified.headers
      .getSetCookie()
      .map((item) => item.split(";")[0] ?? "")
      .filter((item) => item.startsWith("mcplain.session_token="))
      .join("; ");
    return { id: String(tables.user.find((item) => item.email === email)?.id), cookie };
  };
  const alice = await signUp("alice@example.com");
  const bob = await signUp("bob@example.com");
  expect(alice.cookie).not.toBe("");
  expect(bob.cookie).not.toBe("");
  expect(alice.id).not.toBe(bob.id);
  return { auth, alice, bob, visitors: [alice, bob, { id: "", cookie: "" }] };
}

async function together<T>(visitors: Account[], ask: (visitor: Account, index: number) => Promise<T>): Promise<{ visitor: Account; answer: T }[]> {
  const asked = Array.from({ length: ROUNDS }, () => visitors).flat();
  return Promise.all(asked.map(async (visitor, index) => ({ visitor, answer: await ask(visitor, index) })));
}

describe("two accounts and a visitor without cookie, many session reads at the same time", () => {
  it("gives each one its own session, and nothing without cookie, on the public route", async () => {
    const { auth, visitors } = await setup();
    const answers = await together(visitors, async (visitor, index) => {
      const response = await auth.handler(new Request(`${ORIGIN}/api/auth/get-session`, { headers: headersOf(index, visitor.cookie) }));
      return { status: response.status, body: (await response.json()) as { user: { id: string }; session: { userId: string } } | null };
    });
    expect(answers).toHaveLength(3 * ROUNDS);
    for (const { visitor, answer } of answers) {
      expect(answer.status).toBe(200);
      if (visitor.id === "") {
        expect(answer.body).toBeNull();
      } else {
        expect([answer.body?.user.id, answer.body?.session.userId]).toEqual([visitor.id, visitor.id]);
      }
    }
  });

  it("does the same on a route whose session comes from a shared middleware", async () => {
    const { auth, visitors } = await setup();
    const answers = await together(visitors, async (visitor, index) => {
      const response = await auth.handler(new Request(`${ORIGIN}/api/auth/list-sessions`, { headers: headersOf(index, visitor.cookie) }));
      return { status: response.status, body: (await response.json()) as unknown };
    });
    for (const { visitor, answer } of answers) {
      if (visitor.id === "") {
        expect(answer.status).toBe(401);
      } else {
        expect(answer.status).toBe(200);
        expect((answer.body as { userId: string }[]).map((item) => item.userId)).toEqual([visitor.id]);
      }
    }
  });

  it("does the same on the internal route read by the API", async () => {
    const { auth, visitors } = await setup();
    const routes = internalRoutes(auth);
    const answers = await together(visitors, async (visitor) => {
      let cookie: string | undefined;
      if (visitor.cookie !== "") {
        cookie = visitor.cookie;
      }
      return routes({ method: "GET", path: SESSION_ROUTE, search: new URLSearchParams(), cookie, body: "" });
    });
    for (const { visitor, answer } of answers) {
      expect(answer.status).toBe(200);
      const user = (answer.body as { user: { id: string } | null }).user;
      if (visitor.id === "") {
        expect(user).toBeNull();
      } else {
        expect(user?.id).toBe(visitor.id);
      }
    }
  });
});
