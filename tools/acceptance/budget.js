// Ends pi before the turn that would follow TOKEN_BUDGET tokens of replies, reasoning included, or a reply that was cut off
// at MAX_TOKENS. A reply cut off earlier only filled the context: pi summarizes its history and goes on. pi waits for this
// handler before it asks the model or runs another tool. Exit code 75 tells this end from a crash.
export default function (pi) {
  let used = 0, cut = false;
  pi.on("message_end", (event) => {
    if (event.message.role !== "assistant") return;
    const output = event.message.usage?.output ?? 0;
    used += output;
    cut ||= event.message.stopReason === "length" && output >= Number(process.env.MAX_TOKENS);
  });
  pi.on("turn_start", async () => {
    if (!cut && used < Number(process.env.TOKEN_BUDGET)) return;
    await new Promise((done) => setTimeout(done, 500)); // the events written so far leave the process
    process.exit(75);
  });
}
