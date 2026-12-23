import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { client } from "some-library";

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool("add", "Add two numbers", { a: z.number(), b: z.number() }, async ({ a, b }) => ({
    content: [{ type: "text", text: String(a + b) }],
  }));
  const relay = new Server({ name: "relay", version: "1.0.0" }, { capabilities: { tools: {} } });
  relay.setRequestHandler(ListToolsRequestSchema, async () => client.listTools());
  relay.setRequestHandler(CallToolRequestSchema, async (request) => client.callTool(request.params));
  return [server, relay];
}
