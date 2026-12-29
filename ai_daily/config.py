"""读取信源与规则。人只在 config/ 里调整，不改单篇内容。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(root=ROOT):
    read = lambda name: json.loads((Path(root) / "config" / name).read_text(encoding="utf-8"))
    return read("sources.json")["sources"], read("rules.json")
