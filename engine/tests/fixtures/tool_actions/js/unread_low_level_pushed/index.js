import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { listMore } from "some-library";

export function build() {
  const server = new Server({ name: "pages", version: "1.0.0" }, { capabilities: { tools: {} } });
  server.setRequestHandler(ListToolsRequestSchema, async () => {
    const tools = [
      { name: "add", description: "Read a page", inputSchema: { type: "object", properties: { url: { type: "string" } } } },
    ];
    tools.push(...listMore());
    return { tools };
  });
  server.setRequestHandler(CallToolRequestSchema, async (request) => {
    if (request.params.name === "add") {
      return { content: [] };
    }
    return { content: [] };
  });
  return server;
}
