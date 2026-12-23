import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { proxyServer } from "mcp-proxy";
import { client } from "some-library";

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool("add", "Add two numbers", { a: z.number(), b: z.number() }, async ({ a, b }) => ({
    content: [{ type: "text", text: String(a + b) }],
  }));
  proxyServer({ server, client, serverCapabilities: {} });
  return server;
}
