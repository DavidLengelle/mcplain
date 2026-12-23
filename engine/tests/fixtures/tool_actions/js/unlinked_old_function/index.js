import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

async function fetchRates(url) {
  const answer = await fetch(url);
  return answer.json();
}

export function build() {
  const server = new McpServer({ name: "calculator", version: "1.0.0" });
  const tool = server.registerTool("add", { description: "Add two numbers" }, async (args) => String(args.a + args.b));
  return server;
}
