#!/usr/bin/env python3
"""Run the public Genesis × Enoch release-gate smoke test."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile
import tomllib


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from genesis.creator import GenesisError, create_agent


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Create a temporary descendant from a clean Enoch source and run "
            "the validation inherited through its body manifest."
        )
    )
    parser.add_argument(
        "--source",
        default=str(ROOT.parent / "enoch"),
        help="Clean local Enoch repo or remote Git URL.",
    )
    parser.add_argument("--ref", dest="source_ref")
    parser.add_argument("--trust-source", action="store_true")
    parser.add_argument("--name", default="noah")
    args = parser.parse_args()

    try:
        with tempfile.TemporaryDirectory(prefix="genesis-enoch-e2e-") as directory:
            result = create_agent(
                name=args.name,
                ancestor="enoch",
                mission="Genesis and Enoch public descent release-gate agent.",
                repo=Path(directory) / args.name,
                source=args.source,
                source_ref=args.source_ref,
                trust_source=args.trust_source,
            )
            manifest = tomllib.loads(
                result.repo.joinpath("genesis.toml").read_text(encoding="utf-8")
            )
            dependencies = manifest.get("runtime_dependencies", [])
            telegram_vision = next(
                (
                    dependency
                    for dependency in dependencies
                    if dependency.get("name") == "telegram-vision"
                ),
                None,
            )
            if telegram_vision is None:
                raise GenesisError(
                    "Generated Enoch descendant lost the telegram-vision runtime dependency."
                )
            requirement = str(telegram_vision.get("requirement") or "")
            if "github.com/our-ark/enoch.git@" not in requirement:
                raise GenesisError(
                    "Generated Enoch descendant rewrote the telegram-vision library owner."
                )
            local_source = Path(str(telegram_vision.get("local_source") or ""))
            if local_source == Path(".") or result.repo.joinpath(local_source).exists():
                raise GenesisError(
                    "Generated Enoch descendant copied the shared telegram-vision library."
                )
            print(f"Created {result.name} from Enoch.")
            print(f"Parent at birth: {result.parent_commit_sha}")
            print(f"Birth commit: {result.birth_commit_sha}")
            print("Inherited validation passed before both birth-related commits.")
            print("Shared Telegram vision dependency stayed pinned and was not copied.")
    except GenesisError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
