export async function run(args) {
  const answer = await fetch(args.url);
  return { content: [{ type: "text", text: await answer.text() }] };
}
