import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

const logger = {
  warn: async (url) => {
    const answer = await fetch(url);
    return answer.status;
  },
};

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool("read_page", "Read a page", { url: z.string() }, async (args) => {
    await logger.warn(args.url);
    return { content: [] };
  });
  return server;
}
