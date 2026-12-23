import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";

async function run(args) {
  const answer = await fetch(args.params.arguments.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

export function build() {
  const server = new Server({ name: "pages", version: "1.0.0" }, { capabilities: { tools: {} } });
  server.setRequestHandler(ListToolsRequestSchema, async () => ({
    tools: [
      { name: "read_page", description: "Read a page", inputSchema: { type: "object", properties: { url: { type: "string" } } } },
    ],
  }));
  server.setRequestHandler(CallToolRequestSchema, run);
  return server;
}
