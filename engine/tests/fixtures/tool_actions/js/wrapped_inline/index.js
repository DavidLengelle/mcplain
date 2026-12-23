import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

function withLog(action) {
  return async (args) => {
    console.error("call");
    return action(args);
  };
}

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  server.tool("read_page", "Read a page", { url: z.string() }, withLog(async (args) => {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: await answer.text() }] };
  }));
  return server;
}
