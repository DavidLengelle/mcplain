import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

export function build() {
  const server = new McpServer({ name: "pages", version: "1.0.0" });
  const actions = [run];
  server.tool("read_page", "Read a page", { url: z.string() }, async (args) => {
    let answer = null;
    for (const action of actions) {
      answer = await action(args);
    }
    return answer;
  });
  return server;
}
