import { FastMCP } from "fastmcp";
import { z } from "zod";

async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

export function build() {
  const server = new FastMCP({ name: "pages", version: "1.0.0" });
  const base = { execute: run };
  server.addTool({ name: "read_page", description: "Read a page", parameters: z.object({ url: z.string() }), ...base });
  return server;
}
