import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { logger } from "./logger.js";

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool("read_page", "Read a page", { url: z.string() }, async (args) => {
    await logger.warn(args.url);
    return { content: [] };
  });
  return server;
}
