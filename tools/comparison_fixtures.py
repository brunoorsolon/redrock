"""Deterministic fixtures for the frozen comparison protocol (docs/qualification/comparison-protocol.md)."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUALIFICATION = ROOT / "docs/qualification"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_manifest() -> dict:
    return load_json(QUALIFICATION / "comparison-protocol.json")


def load_tool_fixture() -> dict:
    return load_json(QUALIFICATION / "comparison-tool-continuation.json")


def load_long_context_fixture() -> dict:
    return load_json(QUALIFICATION / "comparison-long-context.json")


def _field_value(rule: dict, index: int) -> int | str:
    if rule["kind"] == "linear_mod":
        return (index * rule["multiplier"] + rule["offset"]) % rule["modulus"]
    if rule["kind"] == "sha256_prefix":
        digest = hashlib.sha256((rule["prefix"] + str(index)).encode("utf-8")).hexdigest()
        return digest[:rule["length"]]
    raise ValueError(f"unknown fixture field kind: {rule['kind']}")


def record_fields(fixture: dict, index: int) -> dict:
    return {name: _field_value(rule, index) for name, rule in fixture["document"]["fields"].items()}


def render_record(fixture: dict, index: int) -> str:
    return fixture["document"]["record_template"].format(index=index, **record_fields(fixture, index))


def document_text(fixture: dict, record_count: int) -> str:
    separator = fixture["document"]["separator"]
    return separator.join(render_record(fixture, i) for i in range(record_count))


def _index_at_depth(record_count: int, depth_percent: int) -> int:
    return (record_count - 1) * depth_percent // 100


def probe_queries(fixture: dict, record_count: int) -> list[dict]:
    queries = []
    for probe in fixture["probes"]:
        index = _index_at_depth(record_count, probe["depth_percent"])
        fields = record_fields(fixture, index)
        values = {"index": index, **fields}
        queries.append({"name": probe["name"], "index": index,
                        "question": probe["question_template"].format(**values),
                        "answer": probe["answer_template"].format(**values)})
    use = fixture["use"]
    values = {}
    crates_sum = 0
    for depth in use["depth_percents"]:
        index = _index_at_depth(record_count, depth)
        fields = record_fields(fixture, index)
        values[f"index_{depth}"] = index
        values[f"seal_{depth}"] = fields["seal"]
        values[f"crates_{depth}"] = fields["crates"]
        crates_sum += fields["crates"]
    values["crates_sum"] = crates_sum
    queries.append({"name": use["name"], "index": [values[f"index_{d}"] for d in use["depth_percents"]],
                    "question": use["question_template"].format(**values),
                    "answer": use["answer_template"].format(**values)})
    return queries


def rendered_prompt(fixture: dict, record_count: int, question: str) -> str:
    return document_text(fixture, record_count) + "\n\n" + question


def rendered_prompts(fixture: dict, record_count: int) -> dict[str, str]:
    document = document_text(fixture, record_count)
    return {query["name"]: document + "\n\n" + query["question"]
            for query in probe_queries(fixture, record_count)}


def fit_record_count(fixture: dict, rung_tokens: int, prompt_tokens) -> tuple[int, int]:
    """Choose the longest leading record prefix that fits the rung and meets minimum occupancy.

    prompt_tokens(record_count) returns the maximum actual tokenized rendered-prompt length
    across all frozen requests for that prefix.
    """
    builder = fixture["input_builder"]
    reserve = builder["output_reserve_tokens"]
    limit = rung_tokens - reserve
    low, high = builder["min_records"], builder["max_records"]
    if prompt_tokens(low) > limit:
        raise ValueError("minimum record prefix plus output reserve does not fit the rung")
    while low < high:
        middle = (low + high + 1) // 2
        if prompt_tokens(middle) <= limit:
            low = middle
        else:
            high = middle - 1
    count = low
    tokens = prompt_tokens(count)
    if tokens < math.ceil(rung_tokens * builder["occupancy_fraction_min"]):
        raise ValueError(f"{tokens} prompt tokens do not meet the {rung_tokens}-token rung occupancy floor")
    return count, tokens
