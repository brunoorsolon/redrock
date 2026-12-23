// Ends pi once its replies have used TOKEN_BUDGET tokens, reasoning included, or one was cut off at MAX_TOKENS. A reply cut
// off earlier only filled the context: pi summarizes its history and goes on. Exit code 75 tells this end from a crash.
// The end comes after the reply's tool calls and before pi asks the model for anything more. Without this, pi may ask for a
// summary after the last reply, also when the agent is done, and a finished run would depend on it. pi waits for the handlers.
export default function (pi) {
  let used = 0, cut = false;
  pi.on("message_end", (event) => {
    if (event.message.role !== "assistant") return;
    const output = event.message.usage?.output ?? 0;
    used += output;
    cut ||= event.message.stopReason === "length" && output >= Number(process.env.MAX_TOKENS);
  });
  const end = async (done) => {
    const limit = cut || used >= Number(process.env.TOKEN_BUDGET);
    if (!limit && !done) return;
    await new Promise((written) => setTimeout(written, 500)); // the events written so far leave the process
    process.exit(limit ? 75 : 0);
  };
  pi.on("turn_end", async ({ message, toolResults }) => {
    // After a failed reply pi decides: it tries again, which starts a turn, or exits and the run counts as unfinished.
    if (!["error", "aborted"].includes(message.stopReason)) await end(message.stopReason === "stop" && !toolResults.length);
  });
  pi.on("turn_start", () => end(false));
}
