import { MCPTool } from "mcp-framework";

export class ReadPage extends MCPTool {
  name = "read_page";
  description = "Read a page";
  schema = {};
  async execute(args) {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: await answer.text() }] };
  }
}
