"""Deterministisk kvalitetsgrind för ändrade filer. Kör före main-publicering.

usage: python scripts/quality_gate.py --base HEAD^
"""
from __future__ import annotations

import argparse
import ast
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IMPORTANT_PATHS = ("schemamotor/", "schemawebb/", "light/", "dodexai/", "dodexskills/")
IMPORTANT_FILES = {"AGENTS.md", "pyproject.toml", "REVIEW.md"}


def find_violations(paths: set[str], root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    code_changed = any(
        p.startswith(IMPORTANT_PATHS) and p.endswith((".py", ".js", ".html"))
        for p in paths
    )
    if code_changed and not any(p.startswith("tests/") for p in paths):
        errors.append("Kodändring saknar medföljande teständring i tests/.")
    if code_changed and not any(p.startswith("docs/") for p in paths):
        errors.append("Kodändring saknar medföljande dokumentationsändring i docs/.")

    validator = root / "schemamotor" / "validate.py"
    if validator.is_file():
        try:
            tree = ast.parse(validator.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""] + [a.name for a in node.names]
                else:
                    continue
                if any("build" in name or name.startswith("schemamotor") for name in names):
                    errors.append("validate.py får inte importera schemamotor eller build.py.")
                    break
        except SyntaxError:
            errors.append("validate.py har ogiltig Python-syntax.")
    return errors


def changed_files(base: str) -> set[str]:
    if not base or base.startswith("-"):
        raise ValueError("Ange en giltig git-referens")
    result = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=ACMR", base, "HEAD"],
        cwd=ROOT, capture_output=True, text=True, check=True,
        timeout=30,
    )
    return {p for p in result.stdout.splitlines() if p}


def main() -> int:
    parser = argparse.ArgumentParser(description="DODEX Quality Gate")
    parser.add_argument("--base", default="HEAD^")
    args = parser.parse_args()
    paths = changed_files(args.base)
    problems = find_violations(paths)
    if problems:
        for problem in problems:
            print("STOPP:", problem)
        return 1
    print("Quality Gate: godkänd grundkontroll för", len(paths), "ändrade filer.")
    print("Kom ihåg: godkänd grind ersätter inte testsvit eller mänsklig granskning.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
