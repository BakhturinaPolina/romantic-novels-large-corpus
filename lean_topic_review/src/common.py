"""Shared helpers: configuration, paths, JSONL I/O, fingerprints and IDs."""

from __future__ import annotations

import glob
import hashlib
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Iterator

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PACKAGE_ROOT.parent
DEFAULT_CONFIG = PACKAGE_ROOT / "configs" / "topic_review.yaml"

REPRESENTATIONS = ("main", "keybert", "pos", "mmr")

# Path fragments that must never feed card building, the review HTML or classification.
FORBIDDEN_INPUT_FRAGMENTS = (
    "stage06_name_cleaning",
    "stage07_",
    "stage08",
    "stage09",
    "stage10",
    "stage11",
    "topic_lookup",
    "taxonomy",
    "radway",
    "goodreads",
    "rating",
    "analysis_frame",
    "books_meta",
    "manual_review",
    "human_review",
)

MOJIBAKE_MARKERS = ("Ã", "â€", "\ufffd", "Â")
NULL_LIKE_TEXT = {"nan", "none", "null", "na", "n/a"}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    with cfg_path.open(encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    cfg["_config_path"] = str(cfg_path.resolve())
    check_input_paths(cfg)
    return cfg


def resolve(path: str | Path | None) -> Path | None:
    if path is None:
        return None
    p = Path(path)
    return p if p.is_absolute() else REPO_ROOT / p


def check_input_paths(cfg: dict[str, Any]) -> None:
    """Reject evidence inputs that point at earlier labels, taxonomies or ratings."""
    candidates = {
        "model.inference_model_dir": cfg.get("model", {}).get("inference_model_dir"),
        "inputs.sentence_topics_glob": cfg.get("inputs", {}).get("sentence_topics_glob"),
        "inputs.corpus_csv_glob": cfg.get("inputs", {}).get("corpus_csv_glob"),
    }
    for key, value in candidates.items():
        if not value:
            continue
        lowered = str(value).lower()
        hits = [frag for frag in FORBIDDEN_INPUT_FRAGMENTS if frag in lowered]
        if hits:
            raise ValueError(f"{key} points at a forbidden source ({', '.join(hits)}): {value}")


def output_dir(cfg: dict[str, Any], *parts: str) -> Path:
    path = resolve(cfg["outputs"]["root"]).joinpath(*parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def experiments_dir(cfg: dict[str, Any], *parts: str) -> Path:
    path = resolve(cfg["outputs"]["experiments"]).joinpath(*parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def sentence_topic_files(cfg: dict[str, Any]) -> list[str]:
    pattern = str(resolve(cfg["inputs"]["sentence_topics_glob"]))
    files = sorted(glob.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No sentence-topic parquet files match {pattern}")
    return files


def sql_file_list(files: Iterable[str]) -> str:
    return "[" + ", ".join("'" + str(f).replace("'", "''") + "'" for f in files) + "]"


def duckdb_connect(cfg: dict[str, Any]):
    import duckdb

    con = duckdb.connect()
    db_cfg = cfg.get("duckdb", {})
    con.execute(f"SET memory_limit = '{db_cfg.get('memory_limit', '4GB')}'")
    con.execute(f"SET threads = {int(db_cfg.get('threads', 4))}")
    tmp = output_dir(cfg, ".duckdb_tmp")
    con.execute(f"SET temp_directory = '{tmp.as_posix()}'")
    con.execute("SET preserve_insertion_order = true")
    return con


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    tmp.replace(path)


def read_json(path: Path) -> Any:
    with Path(path).open(encoding="utf-8") as fh:
        return json.load(fh)


def write_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    tmp.replace(path)


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    path = Path(path)
    if not path.exists():
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parquet_fingerprint(path: str | Path, full_hash: bool = False) -> dict[str, Any]:
    """Cheap fingerprint for large parquet files: size, row count and footer hash."""
    import pyarrow.parquet as pq

    path = Path(path)
    size = path.stat().st_size
    with path.open("rb") as fh:
        fh.seek(size - 8)
        tail = fh.read(8)
        footer_len = int.from_bytes(tail[:4], "little")
        fh.seek(size - 8 - footer_len)
        footer = fh.read(footer_len)
    info: dict[str, Any] = {
        "path": str(path),
        "size_bytes": size,
        "num_rows": pq.ParquetFile(path).metadata.num_rows,
        "footer_sha256": hashlib.sha256(footer).hexdigest(),
    }
    if full_hash:
        info["sha256"] = sha256_file(path)
    return info


def file_fingerprint(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        return {"path": str(path), "exists": False}
    return {"path": str(path), "size_bytes": path.stat().st_size, "sha256": sha256_file(path)}


def book_salt(cfg: dict[str, Any]) -> str:
    return os.environ.get("LTR_BOOK_ID_SALT") or cfg.get("book_id_salt", "lean-topic-review")


def anon_book_id(work_id: Any, salt: str) -> str:
    return "B" + hashlib.sha256(f"{salt}:{work_id}".encode("utf-8")).hexdigest()[:10]


def make_sentence_id(book_id: str, chapter_index: Any, sentence_index: Any) -> str:
    return f"{book_id}.{int(chapter_index)}.{int(sentence_index)}"


def stable_int(value: Any) -> int:
    return int(hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:15], 16)


def normalize_text(text: str) -> str:
    return " ".join(str(text).lower().split())


def text_flags(text: str | None, short_tokens: int = 3) -> list[str]:
    if text is None or not str(text).strip():
        return ["empty"]
    flags = []
    stripped = str(text).strip()
    if stripped.lower() in NULL_LIKE_TEXT:
        flags.append("null_like_text")
    if len(stripped.split()) < short_tokens:
        flags.append("very_short")
    if any(marker in stripped for marker in MOJIBAKE_MARKERS):
        flags.append("possible_mojibake")
    return flags


def software_versions() -> dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    versions = {"python": sys.version.split()[0], "platform": platform.platform()}
    for name in ("duckdb", "pyarrow", "numpy", "jsonschema", "pyyaml", "openai"):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = "not installed"
    return versions


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
