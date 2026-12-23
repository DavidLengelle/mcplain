async function read(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}

export const run = read;
