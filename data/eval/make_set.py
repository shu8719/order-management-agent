"""評価の組を作る（設定は組ごとに固定。作り直してもバイト単位で同じ物ができる）。

    uv run --project services/backend python data/eval/make_set.py --set v1 \\
        --font "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"
    uv run --project services/backend python data/eval/make_set.py --set v1 --font ... --check

PDF と正解 JSON は `data/eval/sets/<組>/files/` に書く（commit しない）。設定・生成器の版・
各ファイルの sha256 は `data/eval/sets/<組>/manifest.json` に書く（commit する）。

- 目録が無ければ、作って目録を書く。
- 目録があれば、一時フォルダに作り直して sha256 を比べ、合えば `files/` を置き直す。
  合わなければ（生成器・マスタ・書体・設定が変わった）何も書き換えずに止まる。
- `--check` は一時フォルダに作り直して比べるだけ（何も書かない）。

生成器（data/dummy/generate.py）・取引先と品番の CSV（data/samples/）を変えたら、目録と合わなく
なる。そのときは組の名前を変えて（v2 など）新しい組を作る（同じ名前の組の中身は変えない）。
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import Any

EVAL = Path(__file__).resolve().parent
REPO = EVAL.parents[1]
DUMMY = REPO / "data" / "dummy"
SAMPLES = REPO / "data" / "samples"
sys.path.insert(0, str(DUMMY))
import generate  # noqa: E402  (data/dummy/generate.py)

SETS_DIR = EVAL / "sets"
# 生成器の版: 出力を決める入力ファイルの中身（変われば版が変わる）
GENERATOR_INPUTS = (
    DUMMY / "generate.py",
    DUMMY / "templates.py",
    SAMPLES / "customers.csv",
    SAMPLES / "products.csv",
)


@dataclass(frozen=True)
class SetConfig:
    seed: int
    count: int
    issue_from: date
    per_customer: int  # 取引先1社あたりの枚数（取引先は CSV の先頭から count / per_customer 社）

    def as_json(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "count": self.count,
            "issue_from": self.issue_from.isoformat(),
            "per_customer": self.per_customer,
        }


SETS: dict[str, SetConfig] = {
    "v1": SetConfig(seed=20261205, count=50, issue_from=date(2026, 11, 2), per_customer=5),
    # v1 に合わせ込みすぎていないかを確かめる組（段4の Task 6）。v1 と別の seed で、
    # 取引先10社に2枚ずつ
    "v1-holdout": SetConfig(seed=20261206, count=20, issue_from=date(2026, 11, 2), per_customer=2),
}


class SetMismatch(RuntimeError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("set does not match manifest: " + ", ".join(problems))
        self.problems = problems


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# PDF のバイトを左右しうる部品の版（目録と run.json に残す。合わないときの手がかり）
LIBRARIES = ("pillow", "numpy", "pypdfium2")


def library_versions() -> dict[str, str]:
    return {name: version(name) for name in LIBRARIES}


def generator_info() -> dict[str, Any]:
    inputs = {str(p.relative_to(REPO)): sha256_file(p) for p in GENERATOR_INPUTS}
    version = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    return {"version": version, "inputs": inputs}


def _customers(config: SetConfig) -> list[str]:
    codes = [c["code"] for c in generate.load_masters().customers]
    if config.count % config.per_customer:
        raise ValueError("count must be a multiple of per_customer")
    wanted = config.count // config.per_customer
    if wanted > len(codes):
        raise ValueError(f"{wanted} customers needed, {len(codes)} in data/samples")
    return codes[:wanted]


def _generate(config: SetConfig, out: Path, font: str | None) -> dict[str, Any]:
    generate.generate(
        count=config.count,
        seed=config.seed,
        out=out,
        font=font,
        hand_font=None,
        issue_from=config.issue_from,
        customers=_customers(config),
    )
    return {
        "settings": config.as_json(),
        "font": {
            "name": Path(font).name if font else None,
            "sha256": sha256_file(Path(font)) if font else None,
        },
        "generator": generator_info(),
        "libraries": library_versions(),
        "files": {p.name: sha256_file(p) for p in sorted(out.iterdir())},
    }


def _read_manifest(set_dir: Path) -> dict[str, Any] | None:
    path = set_dir / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _differences(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for key in ("settings", "font"):
        if expected.get(key) != actual.get(key):
            problems.append(key)
    if expected["generator"]["version"] != actual["generator"]["version"]:
        old, new = expected["generator"]["inputs"], actual["generator"]["inputs"]
        problems += [f"generator input {k}" for k in sorted(new) if old.get(k) != new[k]]
    old_files, new_files = expected["files"], actual["files"]
    problems += sorted(
        n for n in old_files.keys() | new_files.keys() if old_files.get(n) != new_files.get(n)
    )
    # 部品の版の違いだけでは合わないとしない（バイトが同じなら同じ組）。合わないときの手がかり
    old_libs: dict[str, str] = expected.get("libraries", {})
    new_libs: dict[str, str] = actual["libraries"]
    if problems:
        problems += [
            f"(hint) {k} {old_libs.get(k)} -> {v}"
            for k, v in sorted(new_libs.items())
            if old_libs.get(k) != v
        ]
    return problems


def check(config: SetConfig, *, set_dir: Path, font: str | None) -> list[str]:
    """作り直して目録と比べ、合わない所（設定・書体・生成器の入力・ファイル名）を返す。"""
    manifest = _read_manifest(set_dir)
    if manifest is None:
        return ["manifest.json missing"]
    with tempfile.TemporaryDirectory() as tmp:
        return _differences(manifest, _generate(config, Path(tmp), font))


def verify_files(set_dir: Path) -> list[str]:
    """`files/` の中身が目録の sha256 と合わないファイル（無い・余分も）の名前を返す。"""
    manifest = _read_manifest(set_dir)
    if manifest is None:
        return ["manifest.json"]
    files = set_dir / "files"
    present: set[str] = {p.name for p in files.iterdir()} if files.is_dir() else set()
    expected: dict[str, str] = manifest["files"]
    return sorted(
        name
        for name in present | expected.keys()
        if name not in present
        or name not in expected
        or sha256_file(files / name) != expected[name]
    )


def build(config: SetConfig, *, set_dir: Path, font: str | None) -> dict[str, Any]:
    """組を作り、目録を返す。目録があって作り直した結果と合わなければ `SetMismatch`
    （何も書き換えない）。"""
    existing = _read_manifest(set_dir)
    with tempfile.TemporaryDirectory() as tmp:
        made = _generate(config, Path(tmp), font)
        if existing is not None:
            problems = _differences(existing, made)
            if problems:
                raise SetMismatch(problems)
        files = set_dir / "files"
        if files.exists():
            shutil.rmtree(files)
        set_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(tmp, files)
    if existing is None:
        (set_dir / "manifest.json").write_text(
            json.dumps(made, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return existing or made


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--set", required=True, choices=sorted(SETS))
    p.add_argument(
        "--font", required=True, help="日本語の出る .ttf/.ttc（目録に名前と sha256 を残す）"
    )
    p.add_argument("--check", action="store_true", help="作り直して目録と比べるだけ")
    p.add_argument("--sets-dir", type=Path, default=SETS_DIR)
    a = p.parse_args(argv)
    config, set_dir = SETS[a.set], a.sets_dir / a.set
    if a.check:
        problems = check(config, set_dir=set_dir, font=a.font)
        if problems:
            print(f"set {a.set} does NOT match its manifest:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1
        print(f"set {a.set}: {config.count} orders match manifest.json")
        return 0
    try:
        manifest = build(config, set_dir=set_dir, font=a.font)
    except SetMismatch as e:
        print(f"set {a.set} does NOT match its manifest; nothing written:", file=sys.stderr)
        for problem in e.problems:
            print(f"  - {problem}", file=sys.stderr)
        print("(make a new set name instead of changing this one)", file=sys.stderr)
        return 1
    print(f"set {a.set}: {len(manifest['files'])} files in {set_dir / 'files'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
