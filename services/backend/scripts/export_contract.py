"""契約（OpenAPI と Firestore の JSON Schema）を書き出す。

Usage: uv run python scripts/export_contract.py [出力先ディレクトリ]
出力先を省くと、リポジトリの `contract/` に書く。
"""

import json
import sys
from pathlib import Path

from juhacchu.api.app import ApiDeps, create_api
from juhacchu.contract.firestore_docs import ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc
from juhacchu.settings import Settings
from juhacchu.testing.fakes import (
    FakeIdentityAdmin,
    FakeTokenVerifier,
    FixedClock,
    InMemoryBlobStore,
    RecordingSummaryStore,
    RecordingTaskQueue,
)

DEFAULT_OUT = Path(__file__).resolve().parents[3] / "contract"
DOC_MODELS = (ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc)


def build_openapi() -> dict[str, object]:
    deps = ApiDeps(
        engine=None,
        blobs=InMemoryBlobStore(),
        tasks=RecordingTaskQueue(),
        summaries=RecordingSummaryStore(),
        identity=FakeIdentityAdmin(),
        clock=FixedClock(),
        verifier=FakeTokenVerifier(),
        settings=Settings(environment="prod"),
    )
    return create_api(deps).openapi()


def build_firestore_schema() -> dict[str, object]:
    """各文書を $defs に置き、トップレベルから参照する1つの JSON Schema にする。"""
    defs: dict[str, object] = {}
    for model in DOC_MODELS:
        schema = model.model_json_schema(ref_template="#/$defs/{model}")
        for name, sub in schema.pop("$defs", {}).items():
            defs[name] = sub
        # 項目ごとの title を消す。json2ts が title から汎用名の型（Date, Status 等）を作るため。
        props: dict[str, dict[str, object]] = schema.get("properties", {})
        for prop in props.values():
            prop.pop("title", None)
        defs[model.__name__] = schema
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "FirestoreDocs",
        "type": "object",
        "properties": {m.__name__: {"$ref": f"#/$defs/{m.__name__}"} for m in DOC_MODELS},
        "required": [m.__name__ for m in DOC_MODELS],
        "additionalProperties": False,
        "$defs": dict(sorted(defs.items())),
    }


def write_contract(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in (
        ("openapi.json", build_openapi()),
        ("firestore.schema.json", build_firestore_schema()),
    ):
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        (out_dir / name).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    write_contract(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT)
