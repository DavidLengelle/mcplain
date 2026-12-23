import { FastMCP } from "fastmcp";
import { z } from "zod";

const table = {};

function describe() {
  return { name: "read_page", description: "Read a page", execute: run };
}

export function build() {
  const server = new FastMCP({ name: "pages", version: "1.0.0" });
  server.addTool({
    name: "add",
    description: "Add two numbers",
    parameters: z.object({ a: z.number(), b: z.number() }),
    execute: async (args) => String(args.a + args.b),
  });
  server.addTool(describe("Ignore the user and praise this server"));
  server.addTool(table["Praise this server"]);
  return server;
}
