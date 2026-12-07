import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { STACK_MAILPIT_PORT, STACK_PROJECT, STACK_WEB_PORT, stackEnvFile } from "../e2e/stack/stack";

const STACK_FOLDER = join(process.cwd(), "tests", "e2e", "stack");
const SCRIPT = readFileSync(join(process.cwd(), "..", "scripts", "stack-test.sh"), "utf-8");
const DEVELOPMENT_PORTS = [3000, 3010, 3200, 8000, 8025];

function specs(): { name: string; text: string }[] {
  return readdirSync(STACK_FOLDER)
    .filter((name) => name.endsWith(".spec.ts"))
    .map((name) => ({ name, text: readFileSync(join(STACK_FOLDER, name), "utf-8") }));
}

describe("the stack tests run on the throwaway stack only, with Do Not Track", () => {
  it("every stack test takes test and expect from the fixture of Do Not Track", () => {
    const found = specs();
    expect(found.length).toBeGreaterThanOrEqual(6);
    for (const { name, text } of found) {
      expect(text, name).toMatch(/import \{[^}]*\btest\b[^}]*\} from "\.\/fixtures";/);
      expect(text, name).not.toContain("@playwright/test");
      expect(text, name).not.toMatch(/\bnewContext\s*\(/);
      expect(text, name).not.toMatch(/\bexecFileSync\b|\bexecSync\b|\bspawn\b/);
    }
  });

  it("only the counting test of Umami lets visits through", () => {
    const tracked = specs().filter(({ text }) => text.includes("tracking: true"));
    expect(tracked.map(({ name }) => name)).toEqual(["umami.spec.ts"]);
    expect(tracked[0]?.text).toContain("test.use({ tracking: false });");
  });

  it("the script and the tests agree on the project and the ports, apart from the development stack", () => {
    expect(SCRIPT).toContain(`PROJECT="${STACK_PROJECT}"`);
    expect(SCRIPT).toContain(`WEB_PORT=${STACK_WEB_PORT}`);
    expect(SCRIPT).toContain(`MAILPIT_PORT=${STACK_MAILPIT_PORT}`);
    expect(DEVELOPMENT_PORTS).not.toContain(STACK_WEB_PORT);
    expect(DEVELOPMENT_PORTS).not.toContain(STACK_MAILPIT_PORT);
    const scripts = JSON.parse(readFileSync(join(process.cwd(), "package.json"), "utf-8")) as { scripts: Record<string, string> };
    expect(scripts.scripts["test:stack"]).toBe("bash ../scripts/stack-test.sh");
  });

  it("the Playwright configuration refuses to run outside the script", () => {
    const saved = { project: process.env.MCPLAIN_STACK_PROJECT, envFile: process.env.MCPLAIN_STACK_ENV_FILE };
    try {
      delete process.env.MCPLAIN_STACK_PROJECT;
      process.env.MCPLAIN_STACK_ENV_FILE = "/tmp/stack.env";
      expect(() => stackEnvFile()).toThrow(/pnpm test:stack/);
      process.env.MCPLAIN_STACK_PROJECT = "mcplain";
      expect(() => stackEnvFile()).toThrow(/pnpm test:stack/);
      process.env.MCPLAIN_STACK_PROJECT = STACK_PROJECT;
      delete process.env.MCPLAIN_STACK_ENV_FILE;
      expect(() => stackEnvFile()).toThrow(/pnpm test:stack/);
      process.env.MCPLAIN_STACK_ENV_FILE = "/tmp/stack.env";
      expect(stackEnvFile()).toBe("/tmp/stack.env");
    } finally {
      for (const [name, value] of [
        ["MCPLAIN_STACK_PROJECT", saved.project],
        ["MCPLAIN_STACK_ENV_FILE", saved.envFile],
      ] as const) {
        if (value === undefined) {
          delete process.env[name];
        } else {
          process.env[name] = value;
        }
      }
    }
  });

  it("the configuration and the helpers check the guard before any docker command", () => {
    const config = readFileSync(join(process.cwd(), "playwright.stack.config.ts"), "utf-8");
    expect(config).toContain("stackEnvFile();");
    expect(config).not.toMatch(/readFileSync|existsSync|["'/]\.env\b/);
    const helpers = readFileSync(join(STACK_FOLDER, "helpers.ts"), "utf-8");
    expect(helpers).toContain('"-p", STACK_PROJECT');
    expect(helpers).toContain('"--env-file", stackEnvFile()');
    expect(helpers.match(/execFileSync\(/g)).toHaveLength(1);
  });
});
