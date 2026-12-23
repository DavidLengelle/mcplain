import { MCPTool } from "mcp-framework";

function make(kind) {
  return async function (args) {
    const answer = await fetch(args.url);
    return { content: [{ type: "text", text: kind + (await answer.text()) }] };
  };
}

export class ReadPage extends MCPTool {
  name = "read_page";
  description = "Read a page";
  schema = {};
  execute = make("a");
}
