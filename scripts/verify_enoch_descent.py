#!/usr/bin/env python3
"""Run the public Genesis × Enoch release-gate smoke test."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from genesis.creator import GenesisError, create_agent, inspect_source
from genesis.extension import (
    AGENT_EXTENSION_API_VERSION,
    create_extension_package,
)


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
            root = Path(directory)
            result = create_agent(
                name=args.name,
                ancestor="enoch",
                mission="Genesis and Enoch public descent release-gate agent.",
                repo=root / args.name,
                source=args.source,
                source_ref=args.source_ref,
                trust_source=args.trust_source,
            )
            inspection = inspect_source(
                ancestor="enoch",
                source=args.source,
                source_ref=args.source_ref,
            )
            if inspection.commit_sha != result.parent_commit_sha:
                raise GenesisError(
                    "Inspected Enoch source does not match the descendant's "
                    "parent-at-birth commit."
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
            descendant_contract = (
                result.repo
                / "src"
                / result.package
                / "extensions"
                / "contracts.py"
            )
            if not descendant_contract.is_file() or (
                f"AGENT_EXTENSION_API_VERSION = {AGENT_EXTENSION_API_VERSION}"
                not in descendant_contract.read_text(encoding="utf-8")
            ):
                raise GenesisError(
                    "Generated Enoch descendant lost AgentExtension API v1."
                )
            extension = create_extension_package(
                "release-gate",
                repo=root / "release-gate-extension",
                description="exercise the public AgentExtension boundary",
                command="release-gate",
                enoch_ref=result.parent_commit_sha,
            )
            _validate_extension_against_enoch(extension.repo, inspection.root)
            print(f"Created {result.name} from Enoch.")
            print(f"Parent at birth: {result.parent_commit_sha}")
            print(f"Birth commit: {result.birth_commit_sha}")
            print("Inherited validation passed before both birth-related commits.")
            print("Shared Telegram vision dependency stayed pinned and was not copied.")
            print(
                "AgentExtension API v1 survived descent and the generated "
                "extension passed Enoch conformance."
            )
    except GenesisError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def _validate_extension_against_enoch(
    extension: Path,
    enoch: Path,
) -> None:
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        part
        for part in (
            str(extension / "src"),
            str(enoch / "src"),
            str(enoch / "libraries" / "provider-kit" / "src"),
            str(enoch / "libraries" / "skill-catalog" / "src"),
            existing_pythonpath,
        )
        if part
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            "-q",
        ],
        cwd=extension,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip()
        raise GenesisError(
            f"Generated extension failed Enoch conformance: {details}"
        )


if __name__ == "__main__":
    raise SystemExit(main())
