import { PageBase } from "./base.js";

export class ReadPage extends PageBase {
  name = "read_page";
  description = "Read a page";
  async execute(args) {
    const answer = await fetch(args.url);
    return answer.text();
  }
}
