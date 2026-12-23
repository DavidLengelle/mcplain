async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

export const readPage = { name: "read_page", description: "Read a page", execute: run };
