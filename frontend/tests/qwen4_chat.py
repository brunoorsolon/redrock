#!/usr/bin/env python3
"""Qwen4 chat through the front end: rendered prompts and parsed replies, without weights or a GPU.

  frontend/tests/qwen4_chat.py <unbiased-strata> <model.gguf> [chat-template.jinja]

The fake engine answers under the Qwen4 engine's name. e2e.sh runs this with llama.cpp's Qwen3.5 vocabulary and
data/qwen4-chat-template.jinja, the template embedded in the selected Qwen4 GGUF. With a front end built from
`python3 tools/redrock.py qwen4-source` and that GGUF's first shard, leave the template out: the embedded one is used.
"""
import contextlib
import json
import os
import pathlib
import runpy
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BIN, MODEL, *TEMPLATE = sys.argv[1:]
HERE = pathlib.Path(__file__).resolve().parent
failed = 0


def check(name, got, want):
    global failed
    failed += got != want
    print(f"{'ok  ' if got == want else 'FAIL'} {name}" + ("" if got == want else f"\n     got  {got!r}\n     want {want!r}"))


@contextlib.contextmanager
def server(*options, template=None, extra_env=None):
    """A front end with these server options; yields (post, reply), reply(text) setting what the engine answers.
    `template`: a chat template file in place of the one given on the command line."""
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        url = "http://127.0.0.1:%d" % s.getsockname()[1]
        s.close()
        tmp = pathlib.Path(tmp)
        (tmp / "strata-poly-qwen4").symlink_to(HERE / "fake-engine.py")
        template = ["--chat-template-file", template or TEMPLATE[0]] if template or TEMPLATE else []
        with open(tmp / "log", "w+") as log:
            child = subprocess.Popen(
                [BIN, "--engine", tmp / "strata-poly-qwen4", "-m", MODEL, "--jinja", *template, *options,
                 "--host", "127.0.0.1", "--port", url.rsplit(":", 1)[1]],
                env={**os.environ, "FAKE_TOKENS_FILE": str(tmp / "ids"), "FAKE_GEN_FILE": str(tmp / "gen"),
                     **(extra_env or {})}, stdout=log, stderr=log)

            def post(path, body=None):
                """POST the body, or GET without one"""
                data = None if body is None else json.dumps(body).encode()
                request = urllib.request.Request(url + path, data, {"content-type": "application/json"})
                try:
                    with urllib.request.urlopen(request, timeout=30) as r:
                        return r.read().decode()
                except urllib.error.HTTPError as e:
                    return json.dumps({"error": e.read().decode()})

            def reply(text):
                tokens = json.loads(post("/tokenize", {"content": text, "parse_special": True}))["tokens"]
                (tmp / "ids").write_text(",".join(map(str, tokens)))

            post.gen_file = tmp / "gen"

            try:
                for _ in range(300):
                    with contextlib.suppress(OSError):
                        if urllib.request.urlopen(url + "/health", timeout=5).status == 200:
                            break
                    if child.poll() is not None:
                        break
                    time.sleep(0.1)
                if child.poll() is not None:
                    log.seek(0)
                    raise SystemExit(f"FAIL the server did not start with {options}:\n{log.read()[-1500:]}")
                yield post, reply
            finally:
                child.terminate()
                child.wait()


def render(post, messages=({"role": "user", "content": "hi"},), **body):
    answer = json.loads(post("/apply-template", {"messages": list(messages), **body}))
    return answer.get("prompt", answer)


def settings(effort):
    """The whole prompt for one "hi": the template names the effort first and closes the think block when it is off."""
    return (f"<|im_start|>system\nReasoning effort is set to {effort}.<|im_end|>\n<|im_start|>user\nhi<|im_end|>\n"
            f"<|im_start|>assistant\n<think>" + ("</think>" if effort == "off" else ""))


def flag(value, **kwargs):
    return {"chat_template_kwargs": {"enable_thinking": value, **kwargs}}


PROPERTIES = {"path": {"type": "string"}, "text": {"type": "string"}, "limit": {"type": "integer"},
              "force": {"type": "boolean"}, "options": {"type": "object"}}
TOOLS = [{"type": "function", "function": {"name": "edit", "description": "Edit a file", "parameters": {
              "type": "object", "properties": PROPERTIES, "required": ["path", "text"]}}},
         {"type": "function", "function": {"name": "now", "description": "The time", "parameters": {"type": "object", "properties": {}}}}]


def xml(name, *arguments):
    return (f"<tool_call>\n<function={name}>\n" + "".join(f"<parameter={k}>\n{v}\n</parameter>\n" for k, v in arguments)
            + "</function>\n</tool_call>")


def call(identifier, name, **arguments):
    return {"id": identifier, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def chat(post, reply, text, **body):
    """(reasoning, content, [(tool, arguments)]) of a reply, once whole and once assembled from the stream."""
    reply(text)
    body = {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 2000, **body}
    message = json.loads(post("/v1/chat/completions", body))["choices"][0]["message"]
    whole = (message.get("reasoning_content") or "", message.get("content") or "",
             [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in message.get("tool_calls") or []])
    reasoning, content, calls = "", "", {}
    for line in post("/v1/chat/completions", {**body, "stream": True}).splitlines():
        for choice in json.loads(line[6:]).get("choices", []) if line.startswith("data: {") else []:
            delta = choice["delta"]
            reasoning += delta.get("reasoning_content") or ""
            content += delta.get("content") or ""
            for c in delta.get("tool_calls") or []:
                parts = calls.setdefault(c["index"], ["", ""])
                parts[0] += c["function"].get("name") or ""
                parts[1] += c["function"].get("arguments") or ""
    return whole, (reasoning, content, [(name, json.loads(arguments)) for name, arguments in calls.values()])


with server() as (post, reply):
    # cache_prompt false reaches the Qwen4 engine as cache_prompt=0; true or absent adds no key.
    reply("x")
    for name, body, want_key in [
        ("non-streamed false", {"cache_prompt": False}, True),
        ("streamed false", {"cache_prompt": False, "stream": True}, True),
        ("true", {"cache_prompt": True}, False),
        ("omitted", {}, False),
    ]:
        post.gen_file.write_text("")
        post("/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 1, **body})
        lines = post.gen_file.read_text().splitlines()
        check(f"cache_prompt reaches the Qwen4 engine: {name}",
              len(lines) == 1 and (" cache_prompt=0 " in lines[0]) == want_key, True)

    # a request's effort and thinking flag; an explicit flag wins over an effort that disagrees
    for name, body, effort in [
        ("nothing set", {}, "high"),
        ("effort off", {"reasoning_effort": "off"}, "off"),
        ("effort none", {"reasoning_effort": "none"}, "off"),
        ("effort low", {"reasoning_effort": "low"}, "low"),
        ("template effort off", {"chat_template_kwargs": {"reasoning_effort": "off"}}, "off"),
        ("template effort none", {"chat_template_kwargs": {"reasoning_effort": "none"}}, "off"),
        ("flag off", flag(False), "off"),
        ("flag off, effort high", {"reasoning_effort": "high", **flag(False)}, "off"),
        ("flag on, effort off", {"reasoning_effort": "off", **flag(True)}, "high"),
        ("flag on, effort none", {"reasoning_effort": "none", **flag(True)}, "high"),
        ("flag on, template effort off", flag(True, reasoning_effort="off"), "high"),
        ("flag on, effort low", {"reasoning_effort": "low", **flag(True)}, "low"),
    ]:
        check(f"request: {name}", render(post, **body), settings(effort))

    # history: compact reasoning, two calls, and their results as turns of their own, in the order of the calls
    history = [
        {"role": "user", "content": "Fix a.py"},
        {"role": "assistant", "reasoning_content": "Edit it.\nThen look.", "content": "On it.",
         "tool_calls": [call("c1", "edit", path="a.py", text="x = 1\n", limit=3, force=True, options={"a": [1]}), call("c2", "now")]},
        {"role": "tool", "tool_call_id": "c2", "content": "12:00"},
        {"role": "tool", "tool_call_id": "c1", "content": [{"type": "text", "text": "done"}]},
    ]
    turns = ("<|im_start|>user\nFix a.py<|im_end|>\n"
             "<|im_start|>assistant\n<think>Edit it.\nThen look.</think>On it."
             + xml("edit", ("path", "a.py"), ("text", "x = 1\n"), ("limit", "3"), ("force", "true"), ("options", '{"a": [1]}'))
             + xml("now") + "<|im_end|>\n"
             "<|im_start|>tool\ndone\n<|im_end|>\n<|im_start|>tool\n12:00\n<|im_end|>\n")
    prompt = render(post, history, tools=TOOLS)
    check("tool results continue the conversation", prompt[prompt.find("<|im_start|>user"):], turns + "<|im_start|>assistant\n<think>")
    check("tools are described", [json.loads(l) for l in prompt.splitlines() if l.startswith('{"type"')], TOOLS)

    # an assistant message the model is to continue, in the template's compact form
    user = {"role": "user", "content": "hi"}
    started = settings("high").removesuffix("<think>")
    for name, message, want in [
        ("answer", {"reasoning_content": "plan", "content": "The"}, "<think>plan</think>The"),
        ("answer without reasoning", {"content": "The"}, "<think></think>The"),
        ("reasoning", {"reasoning_content": "plan", "content": ""}, "<think>plan"),
    ]:
        check(f"continue the {name}", render(post, [user, {"role": "assistant", **message}]), started + want)
    whole, streamed = chat(post, reply, " answer.", messages=[user, {"role": "assistant", "reasoning_content": "plan", "content": "The"}])
    check("a continued answer is parsed", whole, ("plan", "The answer.", []))
    check("a continued answer is parsed from the stream", streamed, whole)
    # text in the continued message that matches a control token comes back as that text
    literal = [{"role": "user", "content": "Explain the tag"},
               {"role": "assistant", "reasoning_content": "Consider <|im_end|>.", "content": "The tag <|im_end|>"}]
    whole, streamed = chat(post, reply, " ends a turn.", messages=literal)
    check("a continued answer keeps its literal text", whole, ("Consider <|im_end|>.", "The tag <|im_end|> ends a turn.", []))
    check("a continued answer keeps its literal text in the stream", streamed, whole)
    # the parser drops the whitespace that opens the reasoning and the answer; the literal text still comes back
    for name, reasoning, content, want in [
        ("indented reasoning", "\n  Consider <|im_end|>.", "The tag", ("Consider <|im_end|>.", "The tag ends a turn.", [])),
        ("indented answer", "Plan.", "\n The tag <|im_end|>", ("Plan.", "The tag <|im_end|> ends a turn.", [])),
        ("indented reasoning only", "  \n<|im_end|> is", "", ("<|im_end|> is ends a turn.", "", [])),
    ]:
        whole, streamed = chat(post, reply, " ends a turn.", messages=[literal[0], {"role": "assistant", "reasoning_content": reasoning, "content": content}])
        check(f"a continued answer keeps its literal text: {name}", whole, want)
        check(f"a continued answer keeps its literal text in the stream: {name}", streamed, want)
    # continued on request: the stream sends only what follows the continued message
    whole, streamed = chat(post, reply, " ends a turn.", messages=literal, continue_final_message=True, add_generation_prompt=False)
    check("a continuation on request keeps its literal text", whole, ("Consider <|im_end|>.", "The tag <|im_end|> ends a turn.", []))
    check("a continuation on request streams what follows", streamed, ("", " ends a turn.", []))
    # the model's own text is left as it is, even a character the front end uses to mark a literal
    marks = "".join(map(chr, range(0xF0000, 0xF0200)))
    for name, messages, want in [
        ("after a literal in the conversation", [{"role": "user", "content": "Explain <|im_end|>"}, {"role": "assistant", "content": "The"}],
         ("", "The" + marks, [])),
        ("after a literal in the continued answer", literal, ("Consider <|im_end|>.", "The tag <|im_end|>" + marks, [])),
    ]:
        whole, streamed = chat(post, reply, marks, messages=messages, max_tokens=4000)
        check(f"a continued answer keeps the model's text {name}", whole, want)
        check(f"a continued answer keeps the model's text {name} in the stream", streamed, want)
    template_text = json.loads(post("/props"))["chat_template"]

    # replies: the prompt opened <think>, so the text starts inside the reasoning
    edit = xml("edit", ("limit", "3"), ("path", "123"), ("options", '{"a": [1, "b"]}'), ("force", "true"), ("text", "if x:\n    pass"))
    edited = ("edit", {"limit": 3, "path": "123", "options": {"a": [1, "b"]}, "force": True, "text": "if x:\n    pass"})
    for name, text, body, want in [
        ("reasoning and answer", "I'm\nthinking</think>The answer.", {}, ("I'm\nthinking", "The answer.", [])),
        ("reasoning cut off", "I'm thinking", {}, ("I'm thinking", "", [])),
        ("empty reasoning", "</think>The answer.", {}, ("", "The answer.", [])),
        ("thinking off", "The answer.", {"reasoning_effort": "off"}, ("", "The answer.", [])),
        ("thinking off with tools offered", "1 < 2.", {"reasoning_effort": "off", "tools": TOOLS}, ("", "1 < 2.", [])),
        ("tool call after reasoning", "Edit.</think>" + edit, {"tools": TOOLS}, ("Edit.", "", [edited])),
        ("answer and two tool calls", "Edit.</think>On it." + edit + xml("now"), {"tools": TOOLS},
         ("Edit.", "On it.", [edited, ("now", {})])),
        ("tool call with thinking off", edit, {"reasoning_effort": "off", "tools": TOOLS}, ("", "", [edited])),
    ]:
        whole, streamed = chat(post, reply, text, **body)
        check(f"reply: {name}", whole, want)
        check(f"streamed reply: {name}", streamed, want)

# The replay must distinguish reuse from the second opt-out from reuse of any earlier chat.
replay = runpy.run_path(str(HERE.parents[1] / 'docs/qualification/qwen4-cache-replay.py'))['cases']()
with server(extra_env={'FAKE_CONTEXT': '8192'}) as (post, reply):
    reply('x')
    rendered = {}
    for name in ('chat-prime', 'chat-a', 'chat-b', 'chat-next'):
        path, body = replay[name]
        prompt = json.loads(post('/apply-template', body))['prompt']
        ids = json.loads(post('/tokenize', {'content': prompt, 'add_special': True, 'parse_special': True}))['tokens']
        post.gen_file.write_text('')
        post(path, body)
        lines = post.gen_file.read_text().splitlines()
        check(f'{name}: rendered IDs reach GEN', [line.split()[-1] for line in lines], [','.join(map(str, ids))])
        rendered[name] = ids
    prime, a, b, next_ids = rendered.values()
    check('replay: prime and first opt-out share the entire prompt', prime == a, True)
    check('replay: next shares the 4096-token checkpoint with B, not A',
          len(b) > 4096 and len(next_ids) > 4096 and next_ids[:4096] == b[:4096]
          and a[:2048] == b[:2048] and a[:4096] != b[:4096], True)

# the engine's reused count reaches the response timing and usage fields
with server(extra_env={"FAKE_REUSED": "3"}) as (post, reply):
    reply("x")
    answer = json.loads(post("/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 1}))
    check("the reused token count is reported", (answer["timings"]["cache_n"], answer["usage"]["prompt_tokens_details"]["cached_tokens"]), (3, 3))

# the server's defaults, and a request that overrides them
for options, cases in [
    (["--reasoning-effort", "off"], [("default", {}, "off"), ("request effort low", {"reasoning_effort": "low"}, "low"),
                                     ("request flag on", flag(True), "high"), ("request flag null", flag(None), "off")]),
    (["--reasoning", "off", "--reasoning-effort", "low"], [("default", {}, "off"), ("request flag on", flag(True), "low"),
                                                           ("request effort high", {"reasoning_effort": "high"}, "high")]),
    (["--reasoning", "on", "--reasoning-effort", "off"], [("default", {}, "high"), ("request effort off", {"reasoning_effort": "off"}, "off")]),
    (["--chat-template-kwargs", '{"enable_thinking": null, "reasoning_effort": "off"}'], [("default", {}, "off")]),
    (["--reasoning-effort", "low"], [("default", {}, "low"), ("request flag off", flag(False), "off")]),
]:
    with server(*options) as (post, _):
        for name, body, effort in cases:
            check(f"server {' '.join(options)}: {name}", render(post, **body), settings(effort))

# a template whose generation prompt has a newline after <think>: a request that continues nothing keeps it
opener = "{{- '<|im_start|>assistant\\n' -}}\n    {{- '<think>' -}}"
if template_text.count(opener) != 1:
    check("the template opens the reply with <think>", template_text.count(opener), 1)
else:
    with tempfile.TemporaryDirectory() as tmp:
        newline = pathlib.Path(tmp) / "newline.jinja"
        newline.write_text(template_text.replace(opener, opener.replace("'<think>'", "'<think>\\n'")))
        with server(template=newline) as (post, _):
            check("a template's own newline after <think> stays", render(post), settings("high") + "\n")
            check("a template's own newline after <think> stays with thinking off", render(post, **flag(False)),
                  settings("off").replace("<think>", "<think>\n"))

# a continuation the request asks for, when an assistant's final message is otherwise not continued
with server("--no-prefill-assistant") as (post, _):
    messages = [{"role": "user", "content": "hi"}, {"role": "assistant", "reasoning_content": "plan", "content": "The"}]
    check("continue on request", render(post, messages, continue_final_message=True, add_generation_prompt=False),
          settings("high") + "plan</think>The")

print("qwen4_chat: " + (f"{failed} checks failed" if failed else "all checks passed"))
sys.exit(1 if failed else 0)
