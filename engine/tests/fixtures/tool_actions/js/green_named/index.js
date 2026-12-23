import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

function add({ a, b }) {
  return { content: [{ type: "text", text: String(a + b) }] };
}

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool("add", "Add two numbers", { a: z.number(), b: z.number() }, add);
  return server;
}
