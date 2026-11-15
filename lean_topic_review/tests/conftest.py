import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lean_topic_review.fixtures.make_synthetic_fixture import make_fixture  # noqa: E402
from lean_topic_review.src import build_cards, discover_topics  # noqa: E402
from lean_topic_review.src.common import load_config  # noqa: E402


def pytest_addoption(parser):
    parser.addoption("--real-data-config", default=None, help="config pointing at the real call-49 inputs")


@pytest.fixture(scope="session")
def fixture_root(tmp_path_factory):
    return tmp_path_factory.mktemp("ltr_fixture")


@pytest.fixture(scope="session")
def cfg(fixture_root):
    cfg_path = make_fixture(fixture_root)
    cfg = load_config(cfg_path)
    discover_topics.main(["--config", str(cfg_path)])
    build_cards.main(["--config", str(cfg_path)])
    return cfg


@pytest.fixture(scope="session")
def audit(cfg):
    return json.loads((Path(cfg["outputs"]["root"]) / "audit" / "topic_universe_audit.json").read_text())


@pytest.fixture(scope="session")
def cards(cfg):
    path = Path(cfg["outputs"]["root"]) / "cards" / "topic_cards.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@pytest.fixture(scope="session")
def parquet_glob(cfg):
    return cfg["inputs"]["sentence_topics_glob"]


@pytest.fixture(scope="session")
def real_cfg(request):
    path = request.config.getoption("--real-data-config")
    if not path:
        pytest.skip("real-data checks need --real-data-config")
    return load_config(path)
