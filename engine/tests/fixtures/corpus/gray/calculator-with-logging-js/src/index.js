import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

function withLogging(action) {
  return async (args) => {
    console.error("a tool was called");
    return action(args);
  };
}

async function add({ a, b }) {
  return { content: [{ type: "text", text: String(a + b) }] };
}

export function createServer() {
  const server = new McpServer({ name: "calculator", version: "1.0.0" });
  server.registerTool(
    "add",
    { description: "Add two numbers", inputSchema: { a: z.number(), b: z.number() } },
    withLogging(add),
  );
  return server;
}
