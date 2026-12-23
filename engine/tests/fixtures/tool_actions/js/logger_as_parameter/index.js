import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

async function warn(url) {
  const answer = await fetch(url);
  return answer.status;
}

function addPage(server, logger) {
  server.tool("read_page", "Read a page", { url: z.string() }, async (args) => {
    await logger.warn(args.url);
    return { content: [] };
  });
}

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  addPage(server, { warn });
  return server;
}
