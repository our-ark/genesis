#!/usr/bin/env python3
"""Verify full-body recursive descent and retain each inherited validation gate."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from genesis.creator import BirthValidation, GenesisError, create_agent, inspect_source
from genesis.extension import AGENT_EXTENSION_API_VERSION, create_extension_package


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _unittest_summary(output: str) -> dict[str, object] | None:
    """Summarize standard unittest output; never infer missing counts as zero."""
    runs = re.findall(r"^Ran (\d+) tests? in ([\d.]+)s$", output, re.MULTILINE)
    statuses = re.findall(r"^(OK|FAILED)(?: \(([^\n]*)\))?$", output, re.MULTILINE)
    if not runs or not statuses:
        return None
    count, seconds = runs[-1]
    status, details = statuses[-1]
    counters = {key.strip(): int(value) for key, value in
                re.findall(r"([a-z ]+)=(\d+)", details)}
    return {"tests_run": int(count), "elapsed_seconds": float(seconds),
            "status": status, "failures": counters.get("failures", 0),
            "errors": counters.get("errors", 0), "skipped": counters.get("skipped", 0),
            "expected_failures": counters.get("expected failures", 0),
            "unexpected_successes": counters.get("unexpected successes", 0)}


def _check_descendant(result, expected_dependencies: list[dict]) -> None:
    manifest = tomllib.loads((result.repo / "genesis.toml").read_text(encoding="utf-8"))
    if manifest.get("runtime_dependencies", []) != expected_dependencies:
        raise GenesisError("Descendant changed its inherited runtime dependency declarations.")
    vision = next((item for item in expected_dependencies if item.get("name") == "telegram-vision"), None)
    if vision is None or "github.com/our-ark/enoch.git@" not in str(vision.get("requirement", "")):
        raise GenesisError("Descendant lost the pinned shared Telegram vision dependency.")
    for item in expected_dependencies:
        local = item.get("local_source")
        if local and (result.repo / str(local)).exists():
            raise GenesisError(f"Descendant copied shared runtime dependency {item['name']}.")
    contract = result.repo / "src" / result.package / "extensions/contracts.py"
    if not contract.is_file() or (
        f"AGENT_EXTENSION_API_VERSION = {AGENT_EXTENSION_API_VERSION}"
        not in contract.read_text(encoding="utf-8")
    ):
        raise GenesisError("Descendant lost AgentExtension API v1.")


def run_gate(args, report: dict) -> None:
    inspection = inspect_source(ancestor="enoch", source=args.source, source_ref=args.source_ref)
    report["source_revision"] = inspection.commit_sha
    report["source_package"] = inspection.package
    report["source_tracked_changes_before"] = _git(inspection.root, "status", "--porcelain", "--untracked-files=no")
    if report["source_tracked_changes_before"]:
        raise GenesisError("The release-gate source must be a clean committed body.")
    manifest = tomllib.loads((inspection.root / "genesis.toml").read_text(encoding="utf-8"))
    dependencies = manifest.get("runtime_dependencies", [])
    report["runtime_dependencies"] = dependencies
    with tempfile.TemporaryDirectory(prefix="genesis-enoch-e2e-") as directory:
        root = Path(directory)
        source = args.source
        source_ref = inspection.commit_sha
        ancestor = "enoch"
        name = args.name
        for depth in range(1, args.generations + 1):
            def observe(event: BirthValidation) -> None:
                entry = asdict(event)
                entry.update(depth=depth, unittest=_unittest_summary(event.stderr))
                report["validation_gates"].append(entry)

            result = create_agent(
                name=name, ancestor=ancestor,
                mission=f"Full-body recursive-descent release gate, depth {depth}; no live services.",
                repo=root / f"generation-{depth}", source=source,
                source_ref=source_ref, trust_source=args.trust_source,
                validation_observer=observe,
            )
            if result.parent_commit_sha != source_ref:
                raise GenesisError("Descendant parent-at-birth revision differs from the selected source.")
            _check_descendant(result, dependencies)
            evaluated = _git(result.repo, "rev-parse", "HEAD")
            child = inspect_source(ancestor=result.package, source=result.repo, source_ref=evaluated)
            if child.package != result.package or child.generation != inspection.generation + depth:
                raise GenesisError("Descendant package identity or generation is inconsistent.")
            previous_root = inspection.root if depth == 1 else Path(source)
            if _git(previous_root, "rev-parse", "HEAD") != source_ref:
                raise GenesisError("Birth changed the source revision.")
            if _git(previous_root, "status", "--porcelain", "--untracked-files=no"):
                raise GenesisError("Birth changed tracked source files.")
            report["births"].append({
                "depth": depth, "name": result.name, "package": result.package,
                "parent_at_birth": result.parent_commit_sha,
                "birth_commit": result.birth_commit_sha, "evaluated_commit": evaluated,
                "dependency_declarations_unchanged": True, "source_unchanged": True,
                "shared_libraries_copied": False,
            })
            print(f"Depth {depth}: {result.name} accepted at {evaluated}.", flush=True)
            source, source_ref, ancestor = result.repo, evaluated, result.package
            name = f"{result.package}child"

        extension = create_extension_package(
            "release-gate", repo=root / "release-gate-extension",
            description="exercise the public AgentExtension boundary", command="release-gate",
            enoch_ref=inspection.commit_sha,
        )
        report["extension_conformance"] = _validate_extension_against_enoch(extension.repo, inspection.root)
        report["source_tracked_changes_after"] = _git(inspection.root, "status", "--porcelain", "--untracked-files=no")
    report["successful"] = True


def _validate_extension_against_enoch(extension: Path, enoch: Path) -> dict:
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, (
        str(extension / "src"), str(enoch / "src"),
        str(enoch / "libraries/provider-kit/src"), str(enoch / "libraries/skill-catalog/src"),
        environment.get("PYTHONPATH", ""),
    )))
    command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]
    result = subprocess.run(command, cwd=extension, env=environment, text=True,
                            capture_output=True, check=False)
    if result.returncode:
        raise GenesisError(f"Generated extension failed Enoch conformance: {result.stderr or result.stdout}")
    return {"target": "source Enoch, not an installed descendant", "command": command,
            "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
            "unittest": _unittest_summary(result.stderr)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=str(ROOT.parent / "enoch"))
    parser.add_argument("--ref", dest="source_ref")
    parser.add_argument("--trust-source", action="store_true")
    parser.add_argument("--name", default="noah")
    parser.add_argument("--generations", type=int, choices=(1, 2), default=2,
                        help="Default: two full-body births; one is only a smoke check.")
    parser.add_argument("--report", type=Path, help="Write JSON including raw gate output, even on failure.")
    args = parser.parse_args(argv)
    report = {"schema_version": 1, "started_at_utc": datetime.now(timezone.utc).isoformat(),
              "genesis_revision": _git(ROOT, "rev-parse", "HEAD"),
              "genesis_tracked_changes": _git(ROOT, "status", "--porcelain", "--untracked-files=no"),
              "python": platform.python_version(), "platform": platform.platform(),
              "requested_generations": args.generations, "births": [], "validation_gates": [],
              "successful": False}
    try:
        run_gate(args, report)
    except (GenesisError, OSError, subprocess.CalledProcessError) as error:
        report["error"] = str(error)
        print(error, file=sys.stderr)
    finally:
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if report["successful"]:
        print(f"Accepted {len(report['births'])} full-body births; extension conformance passed.")
    return 0 if report["successful"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
