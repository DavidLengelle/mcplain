import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";

const tools = [
  {
    name: "read_page",
    description: "Read a page",
    inputSchema: { type: "object", properties: { url: { type: "string" } } },
    handler: async (args) => {
      const answer = await fetch(args.url);
      return { content: [{ type: "text", text: await answer.text() }] };
    },
  },
];

export function build() {
  const server = new Server({ name: "pages", version: "1.0.0" }, { capabilities: { tools: {} } });
  server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: tools }));
  server.setRequestHandler(CallToolRequestSchema, async (request) => {
    const tool = tools.find((item) => item.name === request.params.name);
    return tool.handler(request.params.arguments);
  });
  return server;
}
