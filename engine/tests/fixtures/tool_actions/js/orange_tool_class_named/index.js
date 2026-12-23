import { MCPTool } from "mcp-framework";

async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

export class ReadPage extends MCPTool {
  name = "read_page";
  description = "Read a page";
  schema = {};
  execute = run;
}
