import { MCPTool } from "mcp-framework";

export class Add extends MCPTool {
  name = "add";
  description = "Add";
  schema = {};
  async execute(args) {
    return String(args.a);
  }
}
