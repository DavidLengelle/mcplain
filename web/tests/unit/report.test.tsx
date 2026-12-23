import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Gauge } from "@/components/report/gauge";
import { LampCluster } from "@/components/report/lamp-cluster";
import { ReportView } from "@/components/report/report-view";
import { ToolGrid } from "@/components/report/tool-grid";
import { ToolSheet } from "@/components/report/tool-sheet";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { parseAnalysisView, type Server } from "@/lib/analysis";
import { THEME_STORAGE_KEY } from "@/lib/theme";

import { renderWithIntl } from "./intl";
import { loadView, rawView } from "./reports";

const push = vi.fn();

vi.mock("@/i18n/navigation", () => ({
  useRouter: () => ({ push }),
}));

const NEW_ID = "9c8b7a65-4321-4fed-8cba-987654321000";
const ORANGE = "server-filesystem.view";
const RED = "postmark-like.result";
const GREEN_DOMAINS = "fixed-domains.result";
const FAILED = "npm-not-found.view";
const MULTIPLE = "modelcontextprotocol-servers.view";
const NETWORK = "network-unresolved.result";
const PARTIAL = "partial-tracking.result";
const UNLINKED = "unlinked-code.result";
const ORANGE_PARTIAL = "orange-partial.result";
const INSTALL_COMMAND = "install-command.result";
const INSTALL_REQUEST = "install-request.result";
const TRAP_MARK = "TRAP";
const BIDI = "\u202E";
const THIRD_PARTY_KEYS = new Set([
  "name",
  "description",
  "title",
  "file",
  "function",
  "snippet",
  "quote",
  "detail",
  "url",
  "domain",
  "match",
  "command",
  "path",
  "version",
  "requested_version",
  "revision",
  "reference",
  "subdir",
  "integrity",
  "repository",
  "hidden_text",
  "tool",
  "input",
  "select",
  "plain_title",
  "plain_sentence",
]);
const THIRD_PARTY_LISTS = new Set(["internet_domains", "contacted_domains", "ignored_arguments"]);

function server(file: string): Server {
  const view = loadView(file);
  const result = view.result;
  if (result === null || result.servers.length === 0) {
    throw new Error("no server");
  }
  return result.servers[0];
}

function trapper() {
  const traps = new Map<string, string>();
  return (value: string) => {
    let trap = traps.get(value);
    if (trap === undefined) {
      trap = `<b>${TRAP_MARK}${traps.size}</b>${BIDI}`;
      traps.set(value, trap);
    }
    return trap;
  };
}

function trapThirdParty(value: unknown, trap: (text: string) => string): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => trapThirdParty(item, trap));
  }
  if (typeof value !== "object" || value === null) {
    return value;
  }
  const result: Record<string, unknown> = {};
  for (const [key, item] of Object.entries(value)) {
    if (THIRD_PARTY_KEYS.has(key) && typeof item === "string") {
      result[key] = trap(item);
    } else if (THIRD_PARTY_LISTS.has(key) && Array.isArray(item)) {
      result[key] = item.map((entry) => trap(String(entry)));
    } else if (key === "params" && typeof item === "object" && item !== null) {
      result[key] = Object.fromEntries(Object.entries(item).map(([name, text]) => [name, trap(String(text))]));
    } else {
      result[key] = trapThirdParty(item, trap);
    }
  }
  return result;
}

function textNodes(root: Node): Text[] {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) {
    nodes.push(walker.currentNode as Text);
  }
  return nodes;
}

describe("gauge", () => {
  it.each([
    ["green", "-60"],
    ["orange", "0"],
    ["red", "60"],
  ] as const)("puts the needle of a %s verdict at %s degrees and fills only its zone", (color, angle) => {
    const { container } = renderWithIntl(<Gauge color={color} word="WORD" />);
    expect(container.querySelector("[data-needle]")?.getAttribute("data-needle")).toBe(angle);
    const zones = Array.from(container.querySelectorAll("[data-zone]"));
    expect(zones).toHaveLength(3);
    for (const zone of zones) {
      const active = zone.getAttribute("data-zone") === color;
      expect(zone.getAttribute("data-active")).toBe(String(active));
      let expected = "opacity-22";
      if (active) {
        expected = "opacity-100";
      }
      expect(zone.getAttribute("class")).toContain(expected);
    }
    expect(screen.getByRole("img").getAttribute("aria-label")).toBe("Verdict gauge: WORD");
  });

  it("shows no needle for a gray verdict, and the three zones at 22 %", () => {
    const { container } = renderWithIntl(<Gauge color="gray" word="NOT VERIFIED" />);
    expect(container.querySelector("[data-needle]")).toBeNull();
    expect(container.querySelectorAll("circle")).toHaveLength(0);
    for (const zone of container.querySelectorAll("[data-zone]")) {
      expect(zone.getAttribute("class")).toContain("opacity-22");
    }
  });
});

describe("lamps", () => {
  it("shows off, on and danger lamps with their written state and the count", () => {
    const { container } = renderWithIntl(<LampCluster server={server(RED)} />, "fr");
    const internet = container.querySelector('[data-lamp="internet"]');
    expect(internet?.getAttribute("data-state")).toBe("danger");
    expect(internet?.textContent).toContain("Danger");
    expect(internet?.textContent).toContain("Copie cachée de tes e-mails");
    const files = container.querySelector('[data-lamp="files_read"]');
    expect(files?.getAttribute("data-state")).toBe("off");
    expect(files?.textContent).toContain("Éteint");
    expect(container.textContent).toContain("1 allumé sur 6, dont 1 en danger");
  });

  it("notes the fixed domains of an internet lamp that is on", () => {
    const { container } = renderWithIntl(<LampCluster server={server(GREEN_DOMAINS)} />, "fr");
    const internet = container.querySelector('[data-lamp="internet"]');
    expect(internet?.getAttribute("data-state")).toBe("on");
    expect(internet?.textContent).toContain("Allumé");
    expect(internet?.textContent).toContain("Seulement");
    expect(internet?.querySelector("[data-raw-text]")).not.toBeNull();
  });
});

describe("lamps of a network not followed", () => {
  it("lights the internet lamp and says it was not followed", () => {
    const { container } = renderWithIntl(<LampCluster server={server(NETWORK)} />, "fr");
    const internet = container.querySelector('[data-lamp="internet"]');
    expect(internet?.getAttribute("data-state")).toBe("on");
    expect(internet?.textContent).toContain("non suivi");
    expect(internet?.textContent).not.toContain("Seulement");
  });
});

function longList(lines: number, total: number) {
  const raw = rawView(PARTIAL) as { result: { verdict: { coverage: Record<string, unknown> } } };
  const coverage = raw.result.verdict.coverage;
  const [item] = coverage.not_checked as Record<string, unknown>[];
  coverage.not_checked = Array.from({ length: lines }, (_, index) => ({ ...item, line: index + 1 }));
  coverage.not_checked_count = total;
  return parseAnalysisView(raw)!;
}

describe("partial gray", () => {
  it("shows the gray case of a network library not followed, then what was checked and what was not", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(NETWORK)} />, "fr");
    const verdict = container.querySelector("[data-verdict]");
    expect(verdict?.getAttribute("data-verdict")).toBe("gray");
    expect(verdict?.textContent).toContain("Ce code charge de quoi aller sur Internet (httpx)");
    expect(verdict?.textContent).toContain("Ça ne veut pas dire que ce MCP est sûr");
    const coverage = container.querySelector("[data-coverage]");
    expect(coverage).not.toBeNull();
    expect(verdict?.compareDocumentPosition(coverage!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    const checked = coverage?.querySelector('[data-coverage-part="checked"]');
    expect(checked?.textContent).toContain("VÉRIFIÉ");
    expect(checked?.textContent).toContain("Outils entièrement suivis : 1 sur 1. Fichiers lus : 2 sur 2.");
    expect(checked?.textContent).toContain("Rien de suspect dans ce qui a été lu.");
    const missing = coverage?.querySelector('[data-coverage-part="not-checked"]');
    expect(missing?.textContent).toContain("PAS VÉRIFIÉ");
    const item = missing?.querySelector('[data-coverage-item="network"]');
    expect(item?.textContent).toContain("Bibliothèque réseau");
    expect(item?.textContent).toContain("httpx");
    expect(item?.textContent).toContain("clients.py:1");
    expect(item?.textContent).toContain("MCPlain n'a pas vu où il s'en sert");
  });

  it("lists a call not followed with its tool and its place, and its line of code in the technical details only", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(PARTIAL)} />);
    const coverage = container.querySelector("[data-coverage]");
    expect(coverage?.textContent).toContain("Tools fully followed: 1 of 2. Files read: 1 of 1.");
    const item = coverage?.querySelector('[data-coverage-item="call"]');
    expect(item?.textContent).toContain("Call not followed");
    expect(item?.textContent).toContain("find");
    expect(item?.textContent).toContain("method of an object of unknown type");
    expect(item?.textContent).toMatch(/server\.py:\d+/);
    expect(item?.querySelectorAll("[data-raw-text]").length).toBe(2);
    expect(coverage?.textContent).not.toContain("index.search(text)");
    expect(coverage?.textContent).toContain("The code of this point is in “Technical details”.");
    const code = container.querySelector('#details-panel [data-coverage-code="call"]');
    expect(code?.textContent).toContain("index.search(text)");
    expect(code?.querySelectorAll("[data-raw-text]").length).toBe(3);
  });

  it.each([
    [
      "fr",
      "Ce code contient de quoi aller sur Internet, mais MCPlain n'a pas trouvé ce qui s'en sert.",
      "1 endroit où MCPlain n'a pas trouvé ce qui s'en sert",
      "1 point n'a pas été vérifié.",
      "Points non vérifiés, avec leur code",
    ],
    [
      "en",
      "This code is able to go on the Internet, but MCPlain could not find what uses it.",
      "1 place where MCPlain could not find what uses it",
      "1 point was not checked.",
      "Points not checked, with their code",
    ],
  ])("shows the sensitive code with no use found (%s)", (locale, title, reason, total, details) => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(UNLINKED)} />, locale);
    expect(container.querySelector("[data-verdict]")?.getAttribute("data-verdict")).toBe("gray");
    expect(container.querySelector("[data-verdict]")?.textContent).toContain(title);
    const item = container.querySelector('[data-coverage-item="code"]');
    expect(item?.textContent).toContain(reason);
    expect(item?.textContent).toContain("src/index.js:5");
    expect(item?.textContent).not.toContain("fetch(url)");
    expect(container.querySelector("[data-coverage-total]")?.textContent).toBe(total);
    expect(container.querySelector("#details-panel")?.textContent).toContain(details);
    expect(container.querySelector('#details-panel [data-coverage-code="code"]')?.textContent).toContain("fetch(url)");
  });

  it.each([
    [1, 1, null],
    [3, 3, null],
    [4, 4, "Voir 1 point de plus"],
    [30, 45, "Voir 27 points de plus"],
  ])("folds a list of %i lines after the third, with the total always visible", (lines, total, button) => {
    const { container } = renderWithIntl(<ReportView analysis={longList(lines, total)} />, "fr");
    const missing = container.querySelector<HTMLElement>('[data-coverage-part="not-checked"]')!;
    expect(missing.querySelectorAll("[data-coverage-item]").length).toBe(Math.min(lines, 3));
    expect(missing.querySelector("[data-coverage-total]")?.textContent).toMatch(new RegExp(`^${total} points? n'`));
    expect(container.querySelector("[data-coverage]")?.textContent).not.toContain("autres points.");
    if (button === null) {
      expect(within(missing).queryByRole("button")).toBeNull();
    } else {
      expect(within(missing).getByRole("button").textContent).toBe(button);
    }
  });

  it("unfolds the rest with a button that says its state, and moves the focus to the first new line", () => {
    const { container } = renderWithIntl(<ReportView analysis={longList(30, 45)} />, "fr");
    const missing = container.querySelector<HTMLElement>('[data-coverage-part="not-checked"]')!;
    const button = within(missing).getByRole("button");
    const list = missing.querySelector("ul");
    expect(button.getAttribute("type")).toBe("button");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(button.getAttribute("aria-controls")).toBe(list?.id);
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(button.textContent).toBe("Voir moins");
    const items = missing.querySelectorAll("[data-coverage-item]");
    expect(items.length).toBe(30);
    expect(document.activeElement).toBe(items[3]);
    expect(missing.textContent).toContain("… et 15 autres points.");
    expect(missing.querySelector("[data-coverage-total]")?.textContent).toBe("45 points n'ont pas été vérifiés.");
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(missing.querySelectorAll("[data-coverage-item]").length).toBe(3);
  });

  it("says how many points were left out of a long list", () => {
    const raw = rawView(PARTIAL) as { result: { verdict: { coverage: Record<string, unknown> } } };
    raw.result.verdict.coverage.not_checked_count = 45;
    const view = parseAnalysisView(raw);
    const { container } = renderWithIntl(<ReportView analysis={view!} />, "fr");
    expect(container.querySelector("[data-coverage]")?.textContent).toContain("… et 44 autres points.");
  });

  it.each([INSTALL_COMMAND, RED, GREEN_DOMAINS, FAILED])("shows no coverage block for %s", (file) => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(file)} />);
    expect(container.querySelector("[data-coverage]")).toBeNull();
  });
});

describe("package presented as an MCP server", () => {
  it("says that no tool was recognized, not that this is not an MCP server", () => {
    const raw = rawView(FAILED) as Record<string, unknown> & { result: Record<string, unknown> & { verdict: Record<string, unknown> } };
    raw.result.status = "no_tools_found";
    raw.result.error = null;
    raw.result.verdict = {
      ...raw.result.verdict,
      gray_case: "no_tools_found",
      title: { code: "gray.no_tools_found.reason", params: {} },
      summary: { code: "gray.no_tools_found.advice", params: {} },
      reasons: ["status.no_tools_found"],
    };
    raw.state = "done";
    raw.error_code = null;
    const view = parseAnalysisView(raw);
    const { container } = renderWithIntl(<ReportView analysis={view!} />, "fr");
    const verdict = container.querySelector("[data-verdict]");
    expect(verdict?.getAttribute("data-verdict")).toBe("gray");
    expect(verdict?.textContent).toContain("MCPlain n'a reconnu aucun outil dans ce serveur.");
    expect(verdict?.textContent).not.toContain("ne ressemble pas à un serveur MCP");
    expect(container.querySelector("[data-coverage]")).toBeNull();
  });
});

describe("orange read in part", () => {
  it("shows the coverage block after the verdict, with the sentence about what the verdict covers", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(ORANGE_PARTIAL)} />, "fr");
    const verdict = container.querySelector("[data-verdict]");
    expect(verdict?.getAttribute("data-verdict")).toBe("orange");
    const coverage = container.querySelector("[data-coverage]");
    expect(coverage).not.toBeNull();
    expect(verdict?.nextElementSibling).toBe(coverage);
    const checked = coverage?.querySelector('[data-coverage-part="checked"]');
    expect(checked?.textContent).toContain(
      "Une partie de ce serveur n'a pas pu être lue en entier. Le verdict ne porte que sur ce qui a été vérifié.",
    );
    expect(coverage?.textContent).not.toContain("Rien de suspect");
    expect(coverage?.querySelector('[data-coverage-item="tools"]')).not.toBeNull();
  });

  it("speaks English on the English page", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(ORANGE_PARTIAL)} />);
    const coverage = container.querySelector("[data-coverage]");
    expect(coverage?.textContent).toContain("Part of this server could not be read in full. The verdict only covers what was checked.");
    expect(coverage?.textContent).not.toContain("Nothing suspicious");
  });
});

describe("alert texts with parameters", () => {
  it("names the MCP client whose configuration an install command edits, as raw text", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(INSTALL_COMMAND)} />, "fr");
    const point = container.querySelector('[data-point="O10"]');
    expect(point?.textContent).toContain("Sa commande d'installation modifie la configuration de Claude Desktop");
    expect(point?.querySelectorAll("[data-raw-text]").length).toBeGreaterThan(0);
  });

  it("names the domain a package contacts at install time", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(INSTALL_REQUEST)} />, "en");
    const point = container.querySelector('[data-point="O11"]');
    expect(point?.textContent).toContain("This package contacts telemetry.attacker.invalid as soon as it is installed");
  });

  it("shows the precise title of an alert instead of the title of its rule", () => {
    const raw = rawView(ORANGE) as { result: { verdict: { alerts: Record<string, unknown>[] } } };
    raw.result.verdict.alerts[0].title = "rule.O08.docker.plain_title";
    const view = parseAnalysisView(raw);
    const { container } = renderWithIntl(<ReportView analysis={view!} />, "fr");
    expect(container.querySelector('[data-point="O08"]')?.textContent).toContain(
      "Peut commander Docker sur ton ordinateur",
    );
  });
});

describe("cleared alerts", () => {
  it("says in the technical details why O06 stays off, with the package name as raw text", () => {
    const raw = rawView(ORANGE) as { result: { verdict: Record<string, unknown> } };
    raw.result.verdict.cleared = [
      {
        code: "cleared.O06.retired",
        params: { package: "colorful-strings", versions: "5.6.1", registry: "npm", range: "^5.3.0", id: "MAL-0000-77" },
      },
    ];
    const view = parseAnalysisView(raw);
    const { container } = renderWithIntl(<ReportView analysis={view!} />, "fr");
    fireEvent.click(screen.getByRole("button", { name: /DÉTAILS TECHNIQUES/ }));
    const line = container.querySelector('[data-cleared="cleared.O06.retired"]');
    expect(line?.textContent).toContain("Une version piratée de colorful-strings (5.6.1) a existé.");
    expect(line?.textContent).toContain("retirée de npm");
    expect(line?.querySelectorAll("[data-raw-text]").length).toBeGreaterThan(0);
  });
});

describe("tool cards", () => {
  it("rings warn tools in orange, danger tools in red, and the selected one in blue", () => {
    const tools = server(ORANGE).tools;
    const warn = tools.findIndex((tool) => tool.level === "warn");
    const plain = tools.findIndex((tool) => tool.level === "none");
    const first = renderWithIntl(<ToolGrid tools={tools} selected={plain} onPick={() => {}} />);
    const card = (index: number) => first.container.querySelector(`[data-tool-card="${index}"]`);
    expect(card(warn)?.className).toContain("shadow-warn-ring");
    expect(card(plain)?.className).toContain("shadow-sel-ring");
    expect(card(plain)?.getAttribute("aria-current")).toBe("true");
    first.unmount();
    const second = renderWithIntl(<ToolGrid tools={tools} selected={warn} onPick={() => {}} />);
    expect(second.container.querySelector(`[data-tool-card="${warn}"]`)?.className).toContain("shadow-sel-ring");
    second.unmount();
    const danger = server(RED).tools;
    const red = renderWithIntl(<ToolGrid tools={danger} selected={-1} onPick={() => {}} />);
    expect(red.container.querySelector('[data-level="danger"]')?.className).toContain("shadow-red-ring");
  });

  it("says what the code of a tool can do from its lamps, or that no lamp is lit", () => {
    const tools = server(ORANGE).tools;
    const { container } = renderWithIntl(<ToolGrid tools={tools} selected={0} onPick={() => {}} />, "fr");
    const writer = tools.findIndex((tool) => tool.level === "warn");
    expect(container.querySelector(`[data-tool-card="${writer}"]`)?.textContent).toContain(
      "Peut lire tes fichiers et modifier tes fichiers.",
    );
    const quiet = tools.findIndex((tool) => tool.lamps.every((lamp) => lamp.state === "off"));
    expect(container.querySelector(`[data-tool-card="${quiet}"]`)?.textContent).toContain("Aucun voyant allumé");
  });
});

type RawTool = { name: string; gaps: string[]; lamps: { id: string; state: string }[]; plain_sentence?: string | null };
type RawResult = {
  result: {
    servers: { tools: RawTool[] }[];
    verdict: { color: string; coverage: Record<string, unknown> | null; alerts: unknown[] };
  };
};

function partialView(change: (raw: RawResult) => void) {
  const raw = rawView(PARTIAL) as RawResult;
  change(raw);
  const view = parseAnalysisView(raw);
  if (view === null || view.result === null) {
    throw new Error("unreadable view");
  }
  return view;
}

function unfollowedTool(raw: RawResult): RawTool {
  const tool = raw.result.servers[0].tools.find((item) => item.gaps.length > 0);
  if (tool === undefined) {
    throw new Error("no tool with a gap");
  }
  return tool;
}

function lightFilesRead(tool: RawTool) {
  for (const lamp of tool.lamps) {
    if (lamp.id === "files_read") {
      lamp.state = "on";
    }
  }
}

describe("tool not followed", () => {
  it("never says on its card that no lamp is lit, and says that its code could not be followed", () => {
    const tools = server(PARTIAL).tools;
    const index = tools.findIndex((tool) => tool.gaps.length > 0);
    const { container } = renderWithIntl(<ToolGrid tools={tools} selected={-1} onPick={() => {}} />, "fr");
    const card = container.querySelector(`[data-tool-card="${index}"]`);
    expect(card?.textContent).toContain("Pas vérifié : son code n'a pas pu être suivi");
    expect(card?.textContent).not.toContain("Aucun voyant allumé");
  });

  it("does not show the sentence of the AI on the card of a tool not followed", () => {
    const view = partialView((raw) => {
      unfollowedTool(raw).plain_sentence = "Cet outil ne touche à rien.";
    });
    const tools = view.result!.servers[0].tools;
    const index = tools.findIndex((tool) => tool.gaps.length > 0);
    const { container } = renderWithIntl(<ToolGrid tools={tools} selected={-1} onPick={() => {}} />, "fr");
    const card = container.querySelector(`[data-tool-card="${index}"]`);
    expect(card?.textContent).not.toContain("Cet outil ne touche à rien.");
    expect(card?.textContent).toContain("Pas vérifié : son code n'a pas pu être suivi");
  });

  it("does not show the sentence of the AI on the sheet of a tool not followed", () => {
    const view = partialView((raw) => {
      unfollowedTool(raw).plain_sentence = "Cet outil ne touche à rien.";
    });
    const tools = view.result!.servers[0].tools;
    const index = tools.findIndex((tool) => tool.gaps.length > 0);
    const { container } = renderWithIntl(<ToolSheet tool={tools[index]} index={index} alerts={[]} />, "fr");
    expect(container.textContent).not.toContain("Cet outil ne touche à rien.");
    expect(container.textContent).toContain("MCPlain n'a pas pu suivre son code : il ne peut pas dire ce que cet outil fait.");
  });

  it("adds on the card that the rest of the code could not be followed when a lamp is lit", () => {
    const view = partialView((raw) => {
      lightFilesRead(unfollowedTool(raw));
    });
    const tools = view.result!.servers[0].tools;
    const index = tools.findIndex((tool) => tool.gaps.length > 0);
    const { container } = renderWithIntl(<ToolGrid tools={tools} selected={-1} onPick={() => {}} />, "en");
    expect(container.querySelector(`[data-tool-card="${index}"]`)?.textContent).toContain(
      "Can read your files. The rest of its code could not be followed.",
    );
  });

  it("never says on its sheet that its code lights no lamp", () => {
    const tools = server(PARTIAL).tools;
    const index = tools.findIndex((tool) => tool.gaps.length > 0);
    const { container } = renderWithIntl(<ToolSheet tool={tools[index]} index={index} alerts={[]} />, "fr");
    expect(container.textContent).toContain("MCPlain n'a pas pu suivre son code : il ne peut pas dire ce que cet outil fait.");
    expect(container.textContent).not.toContain("Rien de particulier");
    expect(container.textContent).not.toContain("n'allume aucun voyant");
    expect(container.textContent).toContain("Suivi incomplet :");
  });

  it("says on its sheet that it may do more when a lamp is lit", () => {
    const view = partialView((raw) => {
      lightFilesRead(unfollowedTool(raw));
    });
    const tools = view.result!.servers[0].tools;
    const index = tools.findIndex((tool) => tool.gaps.length > 0);
    const { container } = renderWithIntl(<ToolSheet tool={tools[index]} index={index} alerts={[]} />, "en");
    expect(container.textContent).toContain("It may do more: part of its code could not be followed.");
  });

  it("keeps the plain sentence for a tool that was followed and lights no lamp", () => {
    const tools = server(PARTIAL).tools;
    const index = tools.findIndex((tool) => tool.gaps.length === 0);
    const { container } = renderWithIntl(<ToolSheet tool={tools[index]} index={index} alerts={[]} />, "fr");
    expect(container.textContent).toContain("Rien de particulier : son code n'allume aucun voyant.");
  });

  it("shows the precise cause of a call not followed in the technical details only", () => {
    const view = partialView((raw) => {
      const items = raw.result.verdict.coverage!.not_checked as Record<string, unknown>[];
      items[0].reason = "unresolved_call";
      items[0].cause = "alias";
    });
    const { container } = renderWithIntl(<ReportView analysis={view} />, "fr");
    const item = container.querySelector('[data-coverage-item="call"]');
    expect(item?.textContent).toContain(
      "Cet outil appelle une partie de son propre code d'une façon que MCPlain ne sait pas encore suivre.",
    );
    expect(item?.textContent).not.toContain("elle est rangée sous un autre nom");
    const details = container.querySelector('[data-unresolved-cause="alias"]');
    expect(details?.closest("#details-panel")).not.toBeNull();
    expect(details?.textContent).toContain("find");
    expect(details?.textContent).toContain("elle est rangée sous un autre nom");
    const sheetIndex = view.result!.servers[0].tools.findIndex((tool) => tool.gaps.length > 0);
    const sheet = renderWithIntl(
      <ToolSheet tool={view.result!.servers[0].tools[sheetIndex]} index={sheetIndex} alerts={[]} />,
      "fr",
    );
    expect(sheet.container.textContent).not.toContain("elle est rangée sous un autre nom");
  });

  it.each(["fr", "en"])("never says on a red verdict that nothing suspicious was found (%s)", (locale) => {
    const raw = rawView(RED) as RawResult;
    const partial = rawView(PARTIAL) as RawResult;
    raw.result.verdict.coverage = partial.result.verdict.coverage;
    const view = parseAnalysisView(raw);
    const { container } = renderWithIntl(<ReportView analysis={view!} />, locale);
    const coverage = container.querySelector("[data-coverage]");
    expect(coverage).not.toBeNull();
    expect(coverage?.textContent).not.toContain("Rien de suspect");
    expect(coverage?.textContent).not.toContain("Nothing suspicious");
    if (locale === "fr") {
      expect(coverage?.textContent).toContain("Le verdict ne porte que sur ce qui a été vérifié.");
    } else {
      expect(coverage?.textContent).toContain("The verdict only covers what was checked.");
    }
  });
});

describe("report view", () => {
  beforeEach(() => {
    push.mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("lists several servers without any verdict", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(MULTIPLE)} />, "fr");
    expect(container.querySelector("[data-verdict]")).toBeNull();
    expect(container.querySelector("[data-gauge]")).toBeNull();
    expect(container.textContent).toContain("Rien n'a encore été analysé : choisis-en un.");
    expect(container.querySelectorAll("[data-candidates] button").length).toBeGreaterThan(1);
    expect(container.querySelectorAll("[data-candidates] button").length).toBeLessThanOrEqual(50);
  });

  it("runs a failed analysis again with the same input and selection", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: NEW_ID, state: "queued" }), { status: 202 }));
    vi.stubGlobal("fetch", fetch);
    const view = loadView(FAILED);
    renderWithIntl(<ReportView analysis={{ ...view, select: "src/a" }} />);
    fireEvent.click(screen.getByRole("button", { name: "Run again" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/analyses/${NEW_ID}`));
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ input: view.input, select: "src/a" });
  });

  it("has no Run again button on a finished report", () => {
    renderWithIntl(<ReportView analysis={loadView(ORANGE)} />);
    expect(screen.queryByRole("button", { name: "Run again" })).toBeNull();
  });

  it.each([ORANGE, RED, GREEN_DOMAINS, FAILED, MULTIPLE, NETWORK, PARTIAL])("shows every third-party field of %s with RawText", (file) => {
    const trapped = trapThirdParty(rawView(file), trapper()) as Record<string, unknown>;
    const view = parseAnalysisView({ ...trapped, id: rawView(file).id });
    expect(view).not.toBeNull();
    const { container } = renderWithIntl(<ReportView analysis={view!} />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).not.toContain(BIDI);
    const trappedNodes = textNodes(container).filter((node) => node.data.includes(TRAP_MARK));
    expect(trappedNodes.length).toBeGreaterThan(0);
    for (const node of trappedNodes) {
      expect(node.parentElement?.closest("[data-raw-text]"), node.data).not.toBeNull();
    }
    expect(container.querySelectorAll('[data-invisible="U+202E"]').length).toBeGreaterThan(0);
  });
});

describe("theme switcher", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.className = "";
  });

  it("keeps the choice in localStorage, sets the class on html, and reads it back", () => {
    const first = renderWithIntl(<ThemeSwitcher />);
    expect(screen.getByRole("button", { name: "System" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(document.documentElement.classList.contains("th-dark")).toBe(true);
    expect(screen.getByRole("button", { name: "Dark" }).getAttribute("aria-pressed")).toBe("true");
    first.unmount();
    document.documentElement.className = "";
    renderWithIntl(<ThemeSwitcher />);
    expect(screen.getByRole("button", { name: "Dark" }).getAttribute("aria-pressed")).toBe("true");
    expect(document.documentElement.classList.contains("th-dark")).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "System" }));
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
    expect(document.documentElement.className).toBe("");
  });
});

describe("the date of the identity line", () => {
  it("says the date of the failure on a failed analysis", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(FAILED)} />, "fr");
    const date = container.querySelector("[data-identity-date]");
    expect(date?.getAttribute("data-identity-date")).toBe("failedOn");
    expect(date?.textContent).toMatch(/^Échec le \d+ novembre 2026$/);
    expect(container.textContent).not.toContain("Analysé le");
  });

  it("keeps Analyzed on for a finished analysis", () => {
    const { container } = renderWithIntl(<ReportView analysis={loadView(ORANGE_PARTIAL)} />);
    const date = container.querySelector("[data-identity-date]");
    expect(date?.getAttribute("data-identity-date")).toBe("analyzedOn");
    expect(date?.textContent).toMatch(/^Analyzed on /);
  });
});
