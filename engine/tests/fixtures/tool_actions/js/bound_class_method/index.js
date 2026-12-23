import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";

class Pages {
  async run(args) {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: await answer.text() }] };
  }

  build() {
    const server = new McpServer({ name: "pages", version: "1.0.0" });
    server.tool("read_page", "Read a page", { url: z.string() }, this.run.bind(this));
    return server;
  }
}

export function build() {
  return new Pages().build();
}
