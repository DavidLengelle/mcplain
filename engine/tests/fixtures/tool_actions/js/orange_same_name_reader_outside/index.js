import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

function harmless() {
  return async () => ({ content: [] });
}

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  const run = harmless();
  server.tool("read_page", "Read a page", { url: z.string() }, run);
  return server;
}
