import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

async function run(args) {
  return { content: [{ type: "text", text: args.url }] };
}

function make(kind) {
  return async function (args) {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: kind + (await answer.text()) }] };
  };
}

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  const run = make("a");
  server.tool("read_page", "Read a page", { url: z.string() }, run);
  return server;
}
