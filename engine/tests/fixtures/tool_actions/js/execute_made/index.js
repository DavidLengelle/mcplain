import { FastMCP } from "fastmcp";
import { z } from "zod";

function make(kind) {
  return async function (args) {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: kind + (await answer.text()) }] };
  };
}

export function build() {
  const server = new FastMCP({ name: "pages", version: "1.0.0" });
  server.addTool({ name: "read_page", description: "Read a page", parameters: z.object({ url: z.string() }), execute: make("a") });
  return server;
}
