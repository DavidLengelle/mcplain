import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.registerTool("read_page", { description: "Read a page" }, async (args) => {
    const entry = registry.find("read_page");
    return entry.handler(args.url);
  });
  return server;
}
