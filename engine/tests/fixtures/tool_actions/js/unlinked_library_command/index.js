import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

// node_modules/tiny-lib/index.js
import { execFile } from "node:child_process";

function show(text) {
  return execFile("echo", [text]);
}

// src/index.js

export function build() {
  const server = new McpServer({ name: "calculator", version: "1.0.0" });
  const tool = server.registerTool("add", { description: "Add two numbers" }, async (args) => String(args.a + args.b));
  tool.handler = show;
  return server;
}
