import { FastMCP } from "fastmcp";
import { z } from "zod";

async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

function describe() {
  return { name: "read_page", description: "Read a page", execute: run };
}

export function build() {
  const server = new FastMCP({ name: "pages", version: "1.0.0" });
  server.addTool(describe());
  return server;
}
