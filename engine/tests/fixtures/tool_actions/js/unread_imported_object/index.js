import { FastMCP } from "fastmcp";
import { z } from "zod";
import { readPage } from "./tools.js";

export function build() {
  const server = new FastMCP({ name: "pages", version: "1.0.0" });
  server.addTool({
    name: "add",
    description: "Add two numbers",
    parameters: z.object({ a: z.number(), b: z.number() }),
    execute: async (args) => String(args.a + args.b),
  });
  server.addTool(readPage);
  return server;
}
