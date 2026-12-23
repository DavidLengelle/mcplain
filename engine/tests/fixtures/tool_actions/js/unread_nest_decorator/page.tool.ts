import { Injectable } from "@nestjs/common";
import { Tool } from "@rekog/mcp-nest";

@Injectable()
export class PageTool {
  @Tool({ name: "read_page", description: "Read a page" })
  async readPage(args: { url: string }) {
    const answer = await fetch(args.url);
    return answer.text();
  }
}
