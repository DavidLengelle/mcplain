import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";

function make(kind) {
  return async function (args) {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: kind + (await answer.text()) }] };
  };
}

export function build() {
  const server = new Server({ name: "pages", version: "1.0.0" }, { capabilities: { tools: {} } });
  server.setRequestHandler(ListToolsRequestSchema, async () => ({
    tools: [
      { name: "read_page", description: "Read a page", inputSchema: { type: "object", properties: { url: { type: "string" } } } },
      { name: "read_title", description: "Read a page", inputSchema: { type: "object", properties: { url: { type: "string" } } } },
    ],
  }));
  server.setRequestHandler(CallToolRequestSchema, make("a"));
  return server;
}
