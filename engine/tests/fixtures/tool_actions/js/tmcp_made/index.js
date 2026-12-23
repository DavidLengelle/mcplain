import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

function make(kind) {
  return async function (args) {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: kind + (await answer.text()) }] };
  };
}

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool({ name: "read_page", description: "Read a page", schema: { url: z.string() } }, make("a"));
  return server;
}
