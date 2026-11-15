"""Stages 4-5: classify topic cards with an LLM (pilot comparison or full run).

Only fields from the evidence cards reach the prompt (``render_evidence`` is a
whitelist). Every response is parsed as JSON and validated against the schema
and semantic rules; one correction request is allowed, after which the topic is
written to errors.jsonl and stays unresolved. Nothing is inferred from free text.

  --stage pilot   all pilot prompts x models on the pilot topics -> experiments/<pilot.name>/<run_key>/
  --stage full    the selected prompt/model on all cards       -> outputs/classifications/<run_key>/
  --dry-run       render prompts and token estimates only; no API calls, no records
  --list-models   show current Claude / GPT / Gemini IDs on OpenRouter
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import jsonschema
import yaml

from .common import (
    experiments_dir,
    file_fingerprint,
    load_config,
    log,
    output_dir,
    read_jsonl,
    resolve,
    sha256_file,
    sha256_text,
    software_versions,
    append_jsonl,
    utc_now,
    write_json,
)

BANNED_LABELS = {
    "emotional moments", "relationship dynamics", "meaningful interaction", "complex feelings",
    "important conversation", "emotional interaction", "romantic moments", "intimate moments",
    "character interactions", "various topics", "mixed topics", "miscellaneous", "general content",
}
PROVIDER_SCHEMA_DROP = {"$schema", "title", "minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum"}
CORRECTION_TEMPLATE = (
    "Your previous answer failed validation:\n{errors}\n"
    "Return a corrected JSON object only, with the same fields and rules."
)


# --- categories, schema and prompts ---------------------------------------

def load_categories(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    return yaml.safe_load(resolve(cfg["classification"]["categories"]).read_text())["categories"]


def load_schema(cfg: dict[str, Any], categories: list[dict[str, Any]]) -> dict[str, Any]:
    schema = json.loads(resolve(cfg["classification"]["schema"]).read_text())
    enum = schema["properties"]["primary_content_category"]["enum"]
    ids = [c["id"] for c in categories]
    if enum != ids:
        raise ValueError(f"Schema category enum {enum} does not match content_categories.yaml {ids}")
    return schema


def render_categories(categories: list[dict[str, Any]]) -> str:
    lines = ["Permitted categories (use the id):"]
    for c in categories:
        lines.append(f"- {c['id']}: {c['definition']} {c['boundary']}")
    return "\n".join(lines)


@dataclass
class Prompt:
    prompt_id: str
    version: str
    evidence_order: str
    system: str
    user: str
    sha: str
    files: list[str]


def load_prompt(cfg: dict[str, Any], prompt_id: str, categories: list[dict[str, Any]], schema: dict[str, Any]) -> Prompt:
    prompts_dir = resolve(cfg["classification"]["prompts_dir"])
    path = prompts_dir / f"{prompt_id}.txt"
    header_text, body = path.read_text(encoding="utf-8").split("\n---\n", 1)
    header = dict(line.split(":", 1) for line in header_text.strip().splitlines())
    header = {k.strip(): v.strip() for k, v in header.items()}
    system_part, user_part = body.split("[user]", 1)
    system_part = system_part.replace("[system]", "", 1).strip()
    shared = (prompts_dir / "shared_rules.txt").read_text(encoding="utf-8").strip()
    contract = (prompts_dir / "output_contract.txt").read_text(encoding="utf-8").strip()
    system = (
        system_part.replace("{shared_rules}", shared)
        .replace("{categories}", render_categories(categories))
        .replace("{output_contract}", contract)
    )
    files = [str(path), str(prompts_dir / "shared_rules.txt"), str(prompts_dir / "output_contract.txt"),
             str(resolve(cfg["classification"]["categories"])), str(resolve(cfg["classification"]["schema"]))]
    sha = sha256_text(system + "\n" + user_part.strip() + "\n" + json.dumps(schema, sort_keys=True))
    return Prompt(header["prompt_id"], header["prompt_version"], header.get("evidence_order", "keywords_first"),
                  system, user_part.strip(), sha, files)


def _fmt_keywords(words: list[dict[str, Any]]) -> str:
    if not words:
        return "(empty)"
    return ", ".join(w["word"] if w["weight"] is None else f"{w['word']} ({w['weight']:.4g})" for w in words)


def render_evidence(card: dict[str, Any], order: str, window: int) -> str:
    """Whitelisted rendering of a card: topic ID, keywords and sentences only."""
    keywords = "\n".join([
        "KEYWORD REPRESENTATIONS",
        f"Main (c-TF-IDF weights): {_fmt_keywords(card['representations']['main'])}",
        f"KeyBERT: {_fmt_keywords(card['representations']['keybert'])}",
        f"POS: {_fmt_keywords(card['representations']['pos'])}",
        f"MMR: {_fmt_keywords(card['representations']['mmr'])}",
    ])
    rep_lines = ["REPRESENTATIVE SENTENCES (examples the model associates most strongly with the topic)"]
    for s in card["representative_sentences"]:
        sid = f"[{s['sentence_id']}]" if s["sentence_id"] else "[no id - cannot be cited]"
        book = f" (book {s['book_id']})" if s["book_id"] else ""
        rep_lines.append(f"{sid}{book} {s['focal']}")
    rnd_lines = [
        "RANDOM SENTENCES FROM RANDOMLY SELECTED BOOKS",
        "(the focal sentence is between >>> and <<<; context lines are NOT assigned to this topic)",
    ]
    for s in card["random_sentences"]:
        rnd_lines.append(f"[{s['sentence_id']}] (book {s['book_id']})")
        rnd_lines.extend(f"    {t}" for t in s["context_before"][-window:] if window)
        rnd_lines.append(f"    >>> {s['focal']} <<<")
        rnd_lines.extend(f"    {t}" for t in s["context_after"][:window] if window)
    head = (f"TOPIC ID: {card['topic_id']}\n"
            f"Assigned sentences in corpus: {card['n_assigned_sentences']}; books containing the topic: {card['n_books']}")
    if order == "keywords_first":
        body = "\n\n".join([keywords, "\n".join(rep_lines), "\n".join(rnd_lines)])
    else:
        body = "\n\n".join(["\n".join(rnd_lines), "\n".join(rep_lines), keywords])
    return f"{head}\n\n{body}"


def build_messages(prompt: Prompt, card: dict[str, Any], window: int) -> list[dict[str, str]]:
    user = prompt.user.replace("{evidence}", render_evidence(card, prompt.evidence_order, window))
    return [{"role": "system", "content": prompt.system}, {"role": "user", "content": user}]


# --- validation -----------------------------------------------------------

def parse_response(text: str) -> dict[str, Any]:
    stripped = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", stripped, re.DOTALL)
    if fence:
        stripped = fence.group(1)
    obj = json.loads(stripped)
    if not isinstance(obj, dict):
        raise ValueError("response is not a JSON object")
    return obj


def validate_output(obj: dict[str, Any], card: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    errors = [f"schema: {e.message}" for e in jsonschema.Draft202012Validator(schema).iter_errors(obj)]
    if errors:
        return errors
    if obj["topic_id"] != card["topic_id"]:
        errors.append(f"topic_id {obj['topic_id']} does not match {card['topic_id']}")
    label = obj["short_content_label"].strip()
    n_words = len(label.split())
    if not 2 <= n_words <= 6:
        errors.append(f"short_content_label must have 2-6 words, got {n_words}")
    if re.sub(r"[^a-z ]", "", label.lower()).strip() in BANNED_LABELS:
        errors.append(f"short_content_label is a banned vague label: {label!r}")
    status, category = obj["classification_status"], obj["primary_content_category"]
    if status == "clear" and category == "mixed_or_unclear":
        errors.append("status 'clear' requires a real category, not mixed_or_unclear")
    if status == "unclear" and category != "mixed_or_unclear":
        errors.append("status 'unclear' requires category mixed_or_unclear")
    valid_ids = {s["sentence_id"] for s in card["representative_sentences"] + card["random_sentences"] if s["sentence_id"]}
    unknown = [i for i in obj["supporting_sentence_ids"] if i not in valid_ids]
    if unknown:
        errors.append(f"supporting_sentence_ids not in the evidence: {unknown}")
    if len(set(obj["supporting_sentence_ids"])) != len(obj["supporting_sentence_ids"]):
        errors.append("supporting_sentence_ids contains duplicates")
    return errors


# --- provider -------------------------------------------------------------

def fetch_model_catalog(api_base: str, timeout: int = 30) -> dict[str, dict[str, Any]]:
    with urllib.request.urlopen(f"{api_base.rstrip('/')}/models", timeout=timeout) as resp:
        data = json.load(resp)["data"]
    return {m["id"]: m for m in data}


def provider_schema(schema: dict[str, Any]) -> dict[str, Any]:
    if isinstance(schema, dict):
        return {k: provider_schema(v) for k, v in schema.items() if k not in PROVIDER_SCHEMA_DROP}
    if isinstance(schema, list):
        return [provider_schema(v) for v in schema]
    return schema


def request_options(model_info: dict[str, Any] | None, schema: dict[str, Any]) -> dict[str, Any]:
    params = set((model_info or {}).get("supported_parameters") or [])
    if "structured_outputs" in params:
        fmt = {"type": "json_schema", "json_schema": {"name": "topic_classification", "strict": True, "schema": provider_schema(schema)}}
    elif "response_format" in params:
        fmt = {"type": "json_object"}
    else:
        fmt = None
    return {"response_format": fmt, "temperature": "temperature" in params or not params, "max_tokens": "max_tokens" in params or not params}


class OpenRouterClient:
    def __init__(self, api_base: str, api_key: str, timeout: int):
        from openai import OpenAI

        self._client = OpenAI(base_url=api_base, api_key=api_key, timeout=timeout, max_retries=0)

    def complete(self, model: str, messages: list[dict[str, str]], options: dict[str, Any], ccfg: dict[str, Any]) -> tuple[str, Any]:
        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if options.get("response_format"):
            kwargs["response_format"] = options["response_format"]
        if options.get("temperature"):
            kwargs["temperature"] = ccfg["temperature"]
        if options.get("max_tokens"):
            kwargs["max_tokens"] = ccfg["max_output_tokens"]
        resp = self._client.chat.completions.create(**kwargs)
        usage = resp.usage.model_dump() if getattr(resp, "usage", None) else None
        return resp.choices[0].message.content or "", {"usage": usage, "response_model": resp.model,
                                                        "finish_reason": resp.choices[0].finish_reason}


def _is_transient(exc: Exception) -> bool:
    import openai

    transient = tuple(t for t in (getattr(openai, n, None) for n in
                      ("APIConnectionError", "APITimeoutError", "RateLimitError", "InternalServerError")) if t)
    if transient and isinstance(exc, transient):
        return True
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and status >= 500


def _call(client, model_id: str, messages, options, ccfg) -> tuple[str, Any]:
    retries = int(ccfg.get("max_transient_retries", 3))
    for attempt in range(retries + 1):
        try:
            return client.complete(model_id, messages, options, ccfg)
        except Exception as exc:  # noqa: BLE001
            if attempt < retries and _is_transient(exc):
                time.sleep(2 ** attempt * 2)
                continue
            raise


def classify_one(client, model_id: str, messages: list[dict[str, str]], options: dict[str, Any],
                 card: dict[str, Any], schema: dict[str, Any], ccfg: dict[str, Any]) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    msgs = list(messages)
    errors: list[str] = []
    for attempt in (1, 2):
        try:
            text, meta = _call(client, model_id, msgs, options, ccfg)
        except Exception as exc:  # noqa: BLE001
            attempts.append({"attempt": attempt, "api_error": f"{type(exc).__name__}: {exc}"})
            return {"status": "failed", "output": None, "attempts": attempts, "errors": [f"api_error: {exc}"]}
        try:
            obj = parse_response(text)
            errors = validate_output(obj, card, schema)
        except (ValueError, json.JSONDecodeError) as exc:
            obj, errors = None, [f"invalid JSON: {exc}"]
        attempts.append({"attempt": attempt, "response_text": text, "errors": errors, **meta})
        if not errors:
            return {"status": "ok", "output": obj, "attempts": attempts, "errors": []}
        msgs = msgs + [{"role": "assistant", "content": text},
                       {"role": "user", "content": CORRECTION_TEMPLATE.format(errors="\n".join(f"- {e}" for e in errors))}]
    return {"status": "failed", "output": None, "attempts": attempts, "errors": errors}


# --- runs -----------------------------------------------------------------

def run_key_for(prompt: Prompt, model_id: str) -> str:
    return f"{prompt.prompt_id}__{model_id.replace('/', '_').replace(':', '_')}__{prompt.sha[:8]}"


def completed_topics(run_dir: Path) -> set[int]:
    return {int(r["topic_id"]) for r in read_jsonl(run_dir / "classifications_raw.jsonl") if r.get("status") == "ok"}


def run_classification(cfg: dict[str, Any], cards: list[dict[str, Any]], prompt: Prompt, model_id: str, run_dir: Path, *,
                       dry_run: bool, client=None, model_info: dict[str, Any] | None = None,
                       schema: dict[str, Any] | None = None, workers: int = 1,
                       progress: Callable[[str], None] = log) -> dict[str, Any]:
    ccfg = cfg["classification"]
    window = int(ccfg.get("prompt_context_window", 2))
    schema = schema or load_schema(cfg, load_categories(cfg))
    run_key = run_key_for(prompt, model_id)
    run_dir.mkdir(parents=True, exist_ok=True)

    if dry_run:
        preview = run_dir / "dry_run"
        preview.mkdir(exist_ok=True)
        total_chars = 0
        for card in cards:
            msgs = build_messages(prompt, card, window)
            text = "\n\n".join(f"===== {m['role'].upper()} =====\n{m['content']}" for m in msgs)
            (preview / f"topic_{card['topic_id']:04d}.txt").write_text(text, encoding="utf-8")
            total_chars += sum(len(m["content"]) for m in msgs)
        summary = {"run_key": run_key, "dry_run": True, "n_topics": len(cards), "prompt_chars": total_chars,
                   "estimated_input_tokens": total_chars // 4}
        write_json(preview / "dry_run_summary.json", summary)
        progress(f"[dry-run] {run_key}: {len(cards)} prompts, ~{total_chars // 4:,} input tokens; no API calls made")
        return summary

    options = request_options(model_info, schema)
    done = completed_topics(run_dir)
    todo = [c for c in cards if c["topic_id"] not in done]
    lock = threading.Lock()
    counts = {"ok": 0, "failed": 0, "skipped_no_evidence": 0}
    progress(f"{run_key}: {len(done)} already done, {len(todo)} to classify (response_format="
             f"{(options['response_format'] or {}).get('type')})")

    def work(card: dict[str, Any]) -> None:
        base = {"topic_id": card["topic_id"], "run_key": run_key, "model_id": model_id,
                "prompt_id": prompt.prompt_id, "prompt_version": prompt.version, "prompt_sha": prompt.sha}
        if card["evidence_status"] == "missing":
            rec = {**base, "status": "skipped_no_evidence", "errors": ["card has no corpus sentences"], "created_at": utc_now()}
            target = "errors.jsonl"
        else:
            result = classify_one(client, model_id, build_messages(prompt, card, window), options, card, schema, ccfg)
            rec = {**base, **result, "created_at": utc_now()}
            target = "classifications_raw.jsonl" if result["status"] == "ok" else "errors.jsonl"
        with lock:
            append_jsonl(run_dir / target, rec)
            counts[rec["status"]] += 1
            n = sum(counts.values())
            if n % 10 == 0 or n == len(todo):
                progress(f"{run_key}: {n}/{len(todo)} (ok {counts['ok']}, failed {counts['failed']})")

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for fut in as_completed([pool.submit(work, c) for c in todo]):
                fut.result()
    else:
        for card in todo:
            work(card)

    n_ok = len(completed_topics(run_dir))
    manifest = {
        "run_key": run_key,
        "updated_at": utc_now(),
        "model_id": model_id,
        "model_catalog_entry": {k: (model_info or {}).get(k) for k in ("id", "name", "created", "context_length", "pricing")},
        "prompt_id": prompt.prompt_id,
        "prompt_version": prompt.version,
        "prompt_sha": prompt.sha,
        "prompt_files": [file_fingerprint(p) for p in prompt.files],
        "request_options": {"response_format": (options["response_format"] or {}).get("type"),
                            "temperature": ccfg["temperature"] if options["temperature"] else "not sent",
                            "max_output_tokens": ccfg["max_output_tokens"] if options["max_tokens"] else "not sent"},
        "n_topics_requested": len(cards),
        "n_ok": n_ok,
        "n_not_ok": len(cards) - n_ok,
        "software": software_versions(),
    }
    write_json(run_dir / "run_manifest.json", manifest)
    return manifest


def load_cards(cfg: dict[str, Any], topic_ids: list[int] | None = None) -> tuple[list[dict[str, Any]], Path]:
    path = output_dir(cfg, "cards") / "topic_cards.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; run: bash lean_topic_review/run.sh cards")
    cards = list(read_jsonl(path))
    if topic_ids:
        missing = sorted(set(topic_ids) - {c["topic_id"] for c in cards})
        if missing:
            raise ValueError(f"No cards for topics {missing}")
        cards = [c for c in cards if c["topic_id"] in set(topic_ids)]
    return cards, path


def resolve_models(api_base: str, model_ids: list[str]) -> dict[str, dict[str, Any]]:
    catalog = fetch_model_catalog(api_base)
    out = {}
    for mid in model_ids:
        if mid not in catalog:
            vendor = mid.split("/")[0]
            near = sorted((m for m in catalog.values() if m["id"].startswith(vendor + "/")), key=lambda m: -m.get("created", 0))[:6]
            raise ValueError(f"Model {mid!r} is not offered by {api_base}. Current {vendor} models: {[m['id'] for m in near]}")
        out[mid] = catalog[mid]
    return out


def list_models(api_base: str) -> None:
    catalog = fetch_model_catalog(api_base)
    for vendor in ("anthropic", "openai", "google"):
        models = sorted((m for m in catalog.values() if m["id"].startswith(vendor + "/") and not m["id"].endswith(":batch")),
                        key=lambda m: -m.get("created", 0))[:8]
        print(f"\n{vendor}:")
        for m in models:
            so = "structured_outputs" in (m.get("supported_parameters") or [])
            p = m.get("pricing", {})
            print(f"  {m['id']:45s} structured={'yes' if so else 'no ':3s} in=${float(p.get('prompt', 0)) * 1e6:.2f}/M out=${float(p.get('completion', 0)) * 1e6:.2f}/M")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--stage", choices=["pilot", "full"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--list-models", action="store_true")
    parser.add_argument("--include-optional-models", action="store_true", help="add pilot.optional_models (e.g. Gemini)")
    parser.add_argument("--topics", default=None, help="comma-separated subset")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    ccfg = cfg["classification"]

    if args.list_models:
        list_models(ccfg["api_base"])
        return
    if not args.stage:
        parser.error("--stage is required")

    categories = load_categories(cfg)
    schema = load_schema(cfg, categories)
    subset = [int(x) for x in args.topics.split(",")] if args.topics else None

    if args.stage == "pilot":
        pcfg = cfg["pilot"]
        cards, cards_path = load_cards(cfg, subset or pcfg["topic_ids"])
        models = list(pcfg["models"]) + (list(pcfg.get("optional_models") or []) if args.include_optional_models else [])
        prompts = [load_prompt(cfg, p, categories, schema) for p in pcfg["prompts"]]
        base_dir = experiments_dir(cfg, pcfg["name"])
    else:
        selected = ccfg.get("selected")
        if not selected and not args.dry_run:
            raise SystemExit("Set classification.selected {prompt, model} in the config after reviewing the pilot.")
        selected = selected or {"prompt": "minimal_evidence_first", "model": cfg["pilot"]["models"][0]}
        cards, cards_path = load_cards(cfg, subset)
        models = [selected["model"]]
        prompts = [load_prompt(cfg, selected["prompt"], categories, schema)]
        base_dir = output_dir(cfg, "classifications")

    client, catalog = None, {}
    if not args.dry_run:
        api_key = os.environ.get(ccfg["api_key_env"])
        if not api_key:
            raise SystemExit(f"Set {ccfg['api_key_env']} (or use --dry-run).")
        catalog = resolve_models(ccfg["api_base"], models)
        client = OpenRouterClient(ccfg["api_base"], api_key, int(ccfg["request_timeout_s"]))

    runs = []
    for prompt in prompts:
        for model_id in models:
            run_dir = base_dir / run_key_for(prompt, model_id)
            runs.append(run_classification(cfg, cards, prompt, model_id, run_dir, dry_run=args.dry_run, client=client,
                                           model_info=catalog.get(model_id), schema=schema, workers=args.workers))
    if args.stage == "pilot" and not args.dry_run:
        write_json(base_dir / "pilot_manifest.json", {
            "updated_at": utc_now(), "topic_ids": [c["topic_id"] for c in cards],
            "cards": {"path": str(cards_path), "sha256": sha256_file(cards_path)},
            "runs": [r["run_key"] for r in runs], "models": models, "prompts": [p.prompt_id for p in prompts],
        })
    log("Done.")


if __name__ == "__main__":
    main()
