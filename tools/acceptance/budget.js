// Ends pi before the turn that would follow TOKEN_BUDGET tokens of replies, reasoning included. pi waits for this handler
// before it asks the model or runs another tool. Exit code 75 tells this end from a crash.
export default function (pi) {
  let used = 0;
  pi.on("message_end", (event) => {
    if (event.message.role === "assistant") used += event.message.usage?.output ?? 0;
  });
  pi.on("turn_start", async () => {
    if (used < Number(process.env.TOKEN_BUDGET)) return;
    await new Promise((done) => setTimeout(done, 500)); // the events written so far leave the process
    process.exit(75);
  });
}
