# Does the server drop a kept-alive connection? (issue #43)

A diagnostic on 2026-12-24 after the graded runs. It is not a graded run. It looks for the cause of the [two dropped connections](../qwen4-http.md#limitations) and did not find it.

One server ran with the files, settings and limits of the graded runs at 98,304 tokens. The client below streams replies of at most two tokens, one after another over a kept-alive connection. The next request leaves 0 to 19 ms after the last byte of the reply.

| Client | Seconds | Requests | Failed |
| --- | ---: | ---: | ---: |
| Node 22 on the host | 25 | 651 | 0 |
| Node in the grading image, through the container network of the coding runs | 45 | 1,187 | 0 |

The replies and prompts were short, so this does not repeat the conditions of the two failures exactly.

```js
// Streams small replies one after another over a kept-alive connection; the next request leaves 0-20 ms after the last byte.
const [url, seconds] = [process.argv[2], +process.argv[3]];
const end = Date.now() + seconds * 1000; let n = 0; const errors = [];
while (Date.now() < end) {
  try {
    const r = await fetch(url + '/v1/chat/completions', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(
      {model: 'qwen4', stream: true, reasoning_effort: 'none', temperature: 0, max_tokens: 2, messages: [{role: 'user', content: 'Reply with exactly: ready'}]})});
    for await (const _ of r.body); if (r.status !== 200) throw new Error('HTTP ' + r.status);
  } catch (e) { errors.push([n, new Date().toISOString(), e.message, e.cause?.code, e.cause?.message]); }
  n++; if (n % 2) await new Promise(f => setTimeout(f, n % 20));
}
console.log(JSON.stringify({requests: n, failed: errors.length, errors: errors.slice(0, 10)}));
```
