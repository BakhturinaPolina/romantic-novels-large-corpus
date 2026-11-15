"""Stage 3: build a single-file, searchable review page for the evidence cards.

The page shows the cards and (optionally) the new classifications only. Human
corrections are kept in the browser's localStorage and leave the page only via
"Export edits", which downloads human_review_edits_<date>.jsonl. Cards are never modified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from .common import load_config, log, output_dir, read_jsonl, resolve, utc_now


def load_classifications(path: Path | None) -> tuple[dict[int, dict[str, Any]], str | None]:
    """Accept a final topic_classifications.jsonl or a run's classifications_raw.jsonl."""
    if path is None or not path.exists():
        return {}, None
    out: dict[int, dict[str, Any]] = {}
    run_key = None
    for rec in read_jsonl(path):
        if "output" in rec:
            if rec.get("status") != "ok":
                continue
            run_key = rec.get("run_key")
            out[int(rec["topic_id"])] = {**rec["output"], "source_run": run_key}
        else:
            out[int(rec["topic_id"])] = rec
            run_key = rec.get("source_run", run_key)
    return out, run_key


def build_html(cards: list[dict[str, Any]], classifications: dict[int, dict[str, Any]],
               categories: list[dict[str, Any]], run_name: str, run_key: str | None) -> str:
    payload = {
        "run_name": run_name,
        "run_key": run_key,
        "created_at": utc_now(),
        "cards": cards,
        "classifications": {str(k): v for k, v in classifications.items()},
        "categories": [{"id": c["id"], "name": c["name"], "definition": c["definition"]} for c in categories],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    payload["build_id"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.replace("__DATA__", data).replace("__TITLE__", f"Topic review - {run_name}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--cards", default=None, help="default: outputs/cards/topic_cards.jsonl")
    parser.add_argument("--classifications", default=None,
                        help="final topic_classifications.jsonl or a run's classifications_raw.jsonl")
    parser.add_argument("--no-classifications", action="store_true", help="evidence only (for blind review)")
    parser.add_argument("--topics", default=None, help="comma-separated subset, e.g. the pilot topics")
    parser.add_argument("--pilot", action="store_true", help="shortcut for --topics <pilot.topic_ids> --no-classifications")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    cards_path = Path(args.cards) if args.cards else output_dir(cfg, "cards") / "topic_cards.jsonl"
    if not cards_path.exists():
        raise FileNotFoundError(f"{cards_path} not found; run: bash lean_topic_review/run.sh cards")
    cards = list(read_jsonl(cards_path))
    subset = [int(x) for x in args.topics.split(",")] if args.topics else None
    if args.pilot:
        subset, args.no_classifications = cfg["pilot"]["topic_ids"], True
    if subset:
        cards = [c for c in cards if c["topic_id"] in set(subset)]

    classifications, run_key = {}, None
    if not args.no_classifications:
        default = output_dir(cfg, "final") / "topic_classifications.jsonl"
        classifications, run_key = load_classifications(Path(args.classifications) if args.classifications else default)

    categories = yaml.safe_load(resolve(cfg["classification"]["categories"]).read_text())["categories"]
    html = build_html(cards, classifications, categories, cfg["run_name"], run_key)
    name = "topic_review_pilot_blind.html" if args.pilot else "topic_review.html"
    out = Path(args.out) if args.out else output_dir(cfg, "review") / name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    log(f"Wrote {out} ({len(cards)} topics, {len(classifications)} classifications)")


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
  :root { --muted:#666; --line:#ddd; --accent:#2457a6; --bg:#fafafa; }
  * { box-sizing: border-box; }
  body { margin:0; font:14px/1.45 system-ui, -apple-system, Segoe UI, sans-serif; color:#222; }
  header { display:flex; gap:10px; align-items:center; flex-wrap:wrap; padding:8px 12px; border-bottom:1px solid var(--line); background:var(--bg); position:sticky; top:0; z-index:2; }
  header input[type=search] { width:280px; padding:4px 6px; }
  header .spacer { flex:1; }
  .wrap { display:flex; height:calc(100vh - 50px); }
  nav { width:300px; overflow:auto; border-right:1px solid var(--line); }
  nav div { padding:4px 10px; cursor:pointer; border-bottom:1px solid #f0f0f0; }
  nav div:hover { background:#f3f6fb; }
  nav div.active { background:#e3ecfa; }
  nav small { color:var(--muted); }
  main { flex:1; overflow:auto; padding:12px 20px 60px; }
  h2 { margin:4px 0 6px; } h3 { margin:18px 0 6px; border-bottom:1px solid var(--line); padding-bottom:2px; }
  .meta { color:var(--muted); }
  .notes { color:#8a5a00; margin:4px 0; padding-left:18px; }
  .reps { display:grid; grid-template-columns:repeat(auto-fit, minmax(170px, 1fr)); gap:12px; }
  .reps table { border-collapse:collapse; width:100%; }
  .reps td { padding:1px 4px; border-bottom:1px solid #f2f2f2; }
  .reps td.w { color:var(--muted); text-align:right; font-variant-numeric:tabular-nums; }
  .sent { padding:5px 0; border-bottom:1px solid #f2f2f2; }
  .sent .id { color:var(--muted); font-size:12px; font-family:monospace; }
  .sent .tag { font-size:11px; padding:0 4px; border:1px solid var(--line); border-radius:3px; color:var(--muted); margin-left:4px; }
  .sent .flag { font-size:11px; color:#a33; margin-left:4px; }
  .sent.support { border-left:3px solid var(--accent); padding-left:6px; }
  .focal { font-weight:600; }
  details { margin:2px 0 0 14px; color:#444; }
  details p { margin:2px 0; }
  details .ctxfocal { font-weight:600; color:#222; }
  .panel { border:1px solid var(--line); border-radius:4px; padding:8px 12px; margin:8px 0; background:var(--bg); }
  .panel label { display:block; margin:4px 0; }
  .panel input[type=text], .panel select, .panel textarea { width:100%; max-width:640px; }
  .warn { color:#8a5a00; font-size:12px; }
  .hidden { display:none !important; }
</style>
</head>
<body>
<header>
  <strong>Topic review</strong>
  <input type="search" id="q" placeholder="Search keywords or sentences">
  <label><input type="checkbox" id="blind"> Blind mode (hide model classification)</label>
  <label>Reviewer <input type="text" id="reviewer" size="10"></label>
  <span class="spacer"></span>
  <span id="editcount" class="meta"></span>
  <button id="export">Export edits</button>
  <label class="meta">Import <input type="file" id="import" accept=".jsonl,.json"></label>
</header>
<div class="wrap">
  <nav id="list"></nav>
  <main id="card"></main>
</div>
<script type="application/json" id="data">__DATA__</script>
<script>
"use strict";
const D = JSON.parse(document.getElementById("data").textContent);
const STORE = "ltr_edits_" + D.run_name;
const CAT = Object.fromEntries(D.categories.map(c => [c.id, c]));
const byId = Object.fromEntries(D.cards.map(c => [c.topic_id, c]));
let current = D.cards.length ? D.cards[0].topic_id : null;

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined) e.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return e;
}
const edits = () => JSON.parse(localStorage.getItem(STORE) || "{}");
const saveEdits = (all) => { localStorage.setItem(STORE, JSON.stringify(all)); updateCount(); };
const blind = () => document.getElementById("blind").checked;
const cls = (tid) => D.classifications[String(tid)] || null;

function searchText(c) {
  if (!c._text) {
    const parts = [];
    for (const rep of Object.values(c.representations)) for (const k of rep) parts.push(k.word);
    for (const s of c.representative_sentences.concat(c.random_sentences)) parts.push(s.focal, ...s.context_before, ...s.context_after);
    c._text = parts.join(" \n ").toLowerCase();
  }
  const m = cls(c.topic_id);
  return c._text + (m && !blind() ? " " + (m.short_content_label || "").toLowerCase() : "");
}

function renderList() {
  const q = document.getElementById("q").value.trim().toLowerCase();
  const list = document.getElementById("list");
  list.replaceChildren();
  const ed = edits();
  for (const c of D.cards) {
    if (q && !searchText(c).includes(q) && String(c.topic_id) !== q) continue;
    const m = cls(c.topic_id);
    const label = blind() ? "" : (m ? (m.short_content_label || m.classification_status) : "");
    const div = el("div", {class: c.topic_id === current ? "active" : "", onclick: () => { current = c.topic_id; render(); }},
      el("strong", {}, "t" + c.topic_id), " ", label, " ",
      el("small", {}, c.evidence_status + (ed[c.topic_id] ? " | edited" : "")));
    list.append(div);
  }
}

function repTable(name, words) {
  const rows = words.length ? words.map(k => el("tr", {}, el("td", {}, k.word), el("td", {class: "w"}, k.weight === null ? "" : Number(k.weight).toPrecision(3))))
                            : [el("tr", {}, el("td", {}, "(empty in model export)"))];
  return el("div", {}, el("strong", {}, name), el("table", {}, rows));
}

function sentenceBlock(s, supporting) {
  const tag = {representative_bertopic: "BERTopic representative", representative_high_similarity: "high similarity", random: "random"}[s.source];
  const flags = s.text_flags.length ? el("span", {class: "flag"}, "[" + s.text_flags.join(", ") + "]") : null;
  const ctx = (s.context_before.length || s.context_after.length)
    ? el("details", {class: "ctx"}, el("summary", {}, "context (not assigned to this topic)"),
        ...s.context_before.map(t => el("p", {}, t)), el("p", {class: "ctxfocal"}, s.focal), ...s.context_after.map(t => el("p", {}, t)))
    : null;
  return el("div", {class: "sent" + (supporting.has(s.sentence_id) ? " support" : "")},
    el("span", {class: "id"}, s.sentence_id || "(not linked to corpus)"), el("span", {class: "tag"}, tag), flags,
    el("div", {class: "focal"}, s.focal), ctx);
}

function classificationPanel(c) {
  const m = cls(c.topic_id);
  if (blind()) return null;
  if (!m) return el("div", {class: "panel meta"}, "No model classification loaded for this topic.");
  const cat = CAT[m.primary_content_category];
  return el("div", {class: "panel"},
    el("div", {}, el("strong", {}, "Model classification: "), m.short_content_label || "(none)"),
    el("div", {}, "Category: ", cat ? cat.name : (m.primary_content_category || "-"), " | status: ", m.classification_status),
    el("div", {class: "meta"}, m.brief_evidence_summary || ""),
    el("div", {class: "meta"}, "Supporting: ", (m.supporting_sentence_ids || []).join(", "), m.source_run ? " | run: " + m.source_run : ""));
}

function reviewPanel(c) {
  const prev = edits()[c.topic_id] || {};
  const label = el("input", {type: "text", value: prev.human_label || ""});
  const cat = el("select", {}, el("option", {value: ""}, "(no change)"), ...D.categories.map(x => {
    const o = el("option", {value: x.id, title: x.definition}, x.name); if (prev.human_category === x.id) o.selected = true; return o; }));
  const status = el("select", {}, ...["", "clear", "mixed", "unclear"].map(v => {
    const o = el("option", {value: v}, v || "(no change)"); if ((prev.human_status || "") === v) o.selected = true; return o; }));
  const note = el("textarea", {rows: "3"}); note.value = prev.note || "";
  const saved = el("span", {class: "meta"}, prev.timestamp ? "saved " + prev.timestamp : "");
  const save = () => {
    const m = cls(c.topic_id) || {};
    const all = edits();
    all[c.topic_id] = {
      topic_id: c.topic_id,
      human_label: label.value.trim() || null,
      human_category: cat.value || null,
      human_status: status.value || null,
      note: note.value.trim() || null,
      reviewer: document.getElementById("reviewer").value.trim() || null,
      model_label: m.short_content_label || null,
      model_category: m.primary_content_category || null,
      model_status: m.classification_status || null,
      model_run_key: m.source_run || D.run_key || null,
      blind_mode: blind(),
      html_build_id: D.build_id,
      timestamp: new Date().toISOString(),
    };
    saveEdits(all); saved.textContent = "saved " + all[c.topic_id].timestamp + " (browser only until exported)"; renderList();
  };
  const clear = () => { const all = edits(); delete all[c.topic_id]; saveEdits(all); render(); };
  return el("div", {class: "panel"}, el("strong", {}, "Your review"),
    el("label", {}, "Short content label", label),
    el("label", {}, "Broad category", cat),
    el("label", {}, "Status", status),
    el("label", {}, "Researcher note", note),
    el("button", {onclick: save}, "Save"), " ", el("button", {onclick: clear}, "Clear"), " ", saved,
    el("div", {class: "warn"}, "Edits are stored in this browser only. Use Export edits to write human_review_edits.jsonl."));
}

function render() {
  renderList();
  const main = document.getElementById("card");
  main.replaceChildren();
  const c = byId[current];
  if (!c) return;
  const m = cls(c.topic_id);
  const supporting = new Set(m && !blind() ? (m.supporting_sentence_ids || []) : []);
  let expanded = false;
  const toggle = el("button", {onclick: () => { expanded = !expanded; main.querySelectorAll("details.ctx").forEach(d => d.open = expanded); }}, "Expand/collapse all context");
  main.append(...[
    el("h2", {}, "Topic " + c.topic_id),
    el("div", {class: "meta"}, (c.n_assigned_sentences ?? "?").toLocaleString() + " assigned sentences | " + (c.n_books ?? "?").toLocaleString() + " books | evidence " + c.evidence_status),
    c.evidence_notes.length ? el("ul", {class: "notes"}, c.evidence_notes.map(n => el("li", {}, n))) : null,
    classificationPanel(c),
    reviewPanel(c),
    el("h3", {}, "Keyword representations"),
    el("div", {class: "reps"}, repTable("Main (c-TF-IDF)", c.representations.main), repTable("KeyBERT", c.representations.keybert),
      repTable("POS", c.representations.pos), repTable("MMR", c.representations.mmr)),
    el("h3", {}, "Representative sentences (" + c.representative_sentences.length + ")"),
    ...c.representative_sentences.map(s => sentenceBlock(s, supporting)),
    el("h3", {}, "Random sentences from randomly selected books (" + c.random_sentences.length + ") "), toggle,
    ...c.random_sentences.map(s => sentenceBlock(s, supporting))].filter(x => x !== null && x !== undefined));
}

function updateCount() { document.getElementById("editcount").textContent = Object.keys(edits()).length + " edits in browser"; }

document.getElementById("q").addEventListener("input", renderList);
document.getElementById("blind").addEventListener("change", () => { localStorage.setItem(STORE + "_blind", blind() ? "1" : "0"); render(); });
document.getElementById("reviewer").addEventListener("change", e => localStorage.setItem(STORE + "_reviewer", e.target.value));
document.getElementById("export").addEventListener("click", () => {
  const lines = Object.values(edits()).sort((a, b) => a.topic_id - b.topic_id).map(r => JSON.stringify(r)).join("\n");
  const blob = new Blob([lines ? lines + "\n" : ""], {type: "application/x-ndjson"});
  const a = el("a", {href: URL.createObjectURL(blob), download: "human_review_edits_" + new Date().toISOString().slice(0, 10) + ".jsonl"});
  document.body.append(a); a.click(); a.remove();
});
document.getElementById("import").addEventListener("change", async e => {
  const file = e.target.files[0]; if (!file) return;
  const all = edits(); let n = 0;
  for (const line of (await file.text()).split("\n")) {
    if (!line.trim()) continue;
    const r = JSON.parse(line);
    if (!(r.topic_id in byId)) continue;
    if (!all[r.topic_id] || (r.timestamp || "") > (all[r.topic_id].timestamp || "")) { all[r.topic_id] = r; n++; }
  }
  saveEdits(all); render(); alert("Imported " + n + " edits");
});
document.getElementById("blind").checked = localStorage.getItem(STORE + "_blind") === "1";
document.getElementById("reviewer").value = localStorage.getItem(STORE + "_reviewer") || "";
updateCount();
render();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
