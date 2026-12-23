import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

const pages = [{ title: "read_page", text: "Read a page", shape: {}, run }];

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool("add", "Add two numbers", { a: z.number(), b: z.number() }, async ({ a, b }) => ({
    content: [{ type: "text", text: String(a + b) }],
  }));
  for (const page of pages) {
    server.tool(page.title, page.text, page.shape, page.run);
  }
  return server;
}
