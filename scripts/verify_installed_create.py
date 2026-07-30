#!/usr/bin/env python3
"""Verify that an installed Genesis package can create a descendant."""

from __future__ import annotations

from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

import genesis


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    package_path = Path(genesis.__file__).resolve()
    if package_path.is_relative_to(ROOT / "src"):
        print(
            f"Expected an installed Genesis package, loaded source from {package_path}.",
            file=sys.stderr,
        )
        return 1
    expected_version = tomllib.loads(
        ROOT.joinpath("pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]
    installed_version = version("genesis")
    if installed_version != expected_version:
        print(
            f"Installed Genesis version {installed_version} does not match "
            f"source version {expected_version}.",
            file=sys.stderr,
        )
        return 1

    with tempfile.TemporaryDirectory(prefix="genesis-installed-e2e-") as directory:
        root = Path(directory)
        source = root / "seed"
        target = root / "nova"
        extension = root / "research-extension"
        cache = root / "cache"
        _create_seed(source)

        default_environment = os.environ.copy()
        default_environment.pop("GENESIS_CACHE_DIR", None)
        default_environment["HOME"] = str(root / "home")
        default_environment["XDG_CACHE_HOME"] = str(root / "xdg-cache")
        default_cache_report = _run(
            [
                sys.executable,
                "-c",
                "from genesis.creator import _cache_root; print(_cache_root())",
            ],
            default_environment,
        ).strip()
        expected_default_cache = (
            root / "home" / "Library" / "Caches" / "our-ark" / "genesis"
            if sys.platform == "darwin"
            else root / "xdg-cache" / "our-ark" / "genesis"
        )
        if Path(default_cache_report).resolve() != expected_default_cache.resolve():
            print(
                f"Installed package selected an unexpected cache: "
                f"{default_cache_report}",
                file=sys.stderr,
            )
            return 1
        if Path(default_cache_report).is_relative_to(package_path.parent):
            print("Installed package selected its own directory as cache.", file=sys.stderr)
            return 1

        environment = os.environ.copy()
        environment["GENESIS_CACHE_DIR"] = str(cache)
        cache_report = _run(
            [
                sys.executable,
                "-c",
                "from genesis.creator import _cache_root; print(_cache_root())",
            ],
            environment,
        ).strip()
        if Path(cache_report).resolve() != cache.resolve():
            print(
                f"Installed package ignored GENESIS_CACHE_DIR: {cache_report}",
                file=sys.stderr,
            )
            return 1

        inspected = _run(
            [
                sys.executable,
                "-m",
                "genesis",
                "inspect-source",
                "--from",
                "seed",
                "--source",
                str(source),
                "--ref",
                "HEAD",
            ],
            environment,
        )
        for expected in (
            "Materialized checkout:",
            "Tracked body files (",
            "- genesis.toml",
            "Runtime dependencies: none",
        ):
            if expected not in inspected:
                print(f"Installed inspection omitted {expected!r}.", file=sys.stderr)
                return 1

        created = _run(
            [
                sys.executable,
                "-m",
                "genesis",
                "create",
                "nova",
                "--from",
                "seed",
                "--source",
                str(source),
                "--ref",
                "HEAD",
                "--mission",
                "Verify installed Genesis creation.",
                "--repo",
                str(target),
            ],
            environment,
        )
        if "Created Nova from Seed." not in created:
            print("Installed CLI did not report a successful birth.", file=sys.stderr)
            return 1
        if not target.joinpath("src", "nova", "identity.yaml").is_file():
            print("Installed CLI did not create the descendant body.", file=sys.stderr)
            return 1
        _run(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-q",
            ],
            environment,
            cwd=target,
        )

        extended = _run(
            [
                sys.executable,
                "-m",
                "genesis",
                "extend",
                "research-extension",
                "--repo",
                str(extension),
                "--description",
                "research a bounded question",
                "--command",
                "research",
            ],
            environment,
        )
        for expected in (
            "Created agent extension research-extension.",
            "Command: /research",
            "Agent Extension API: 1",
            "Enoch: 0.4.0",
        ):
            if expected not in extended:
                print(
                    f"Installed extension scaffold omitted {expected!r}.",
                    file=sys.stderr,
                )
                return 1
        manifest = extension / "agent-extension.toml"
        project = extension / "pyproject.toml"
        conformance = extension / "tests" / "test_research_extension_extension.py"
        if not all(path.is_file() for path in (manifest, project, conformance)):
            print(
                "Installed CLI did not create the complete extension package.",
                file=sys.stderr,
            )
            return 1
        project_data = tomllib.loads(project.read_text(encoding="utf-8"))
        manifest_data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        entry_points = project_data["project"]["entry-points"][
            "our_ark.extensions"
        ]
        if entry_points.get("research-extension") != (
            "research_extension.extension:create_extension"
        ):
            print("Generated package omitted extension discovery.", file=sys.stderr)
            return 1
        if (
            manifest_data.get("api_version") != 1
            or manifest_data.get("host_version") != "0.4.0"
        ):
            print(
                "Generated package omitted stable extension provenance.",
                file=sys.stderr,
            )
            return 1
        if "AgentExtensionConformanceMixin" not in conformance.read_text(
            encoding="utf-8"
        ):
            print("Generated package omitted extension conformance.", file=sys.stderr)
            return 1

    print(f"Installed Genesis {installed_version}: {package_path}")
    print(
        "Installed inspect, create, extend, inherited validation, and "
        "descendant tests passed."
    )
    return 0


def _run(
    command: list[str],
    environment: dict[str, str],
    *,
    cwd: Path | None = None,
) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{' '.join(command)} failed: {detail}")
    return result.stdout


def _create_seed(source: Path) -> None:
    files = {
        ".gitignore": "__pycache__/\n*.pyc\n",
        "bin/seed": (
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            'ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"\n'
            'PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" '
            "python3 -m seed \"$@\"\n"
        ),
        "genesis.toml": (
            "schema_version = 1\n"
            'package = "seed"\n'
            'body_paths = [".gitignore", "bin", "pyproject.toml", '
            '"src/seed", "tests"]\n'
            'validation = ["-m", "unittest", "discover", "-s", "tests"]\n'
        ),
        "pyproject.toml": (
            "[project]\n"
            'name = "seed"\n'
            'version = "0.1.0"\n'
            'requires-python = ">=3.11"\n'
            "dependencies = []\n\n"
            "[project.scripts]\n"
            'seed = "seed.__main__:main"\n\n'
            "[build-system]\n"
            'requires = ["setuptools>=77"]\n'
            'build-backend = "setuptools.build_meta"\n\n'
            "[tool.setuptools.packages.find]\n"
            'where = ["src"]\n'
        ),
        "src/seed/__init__.py": '"""Synthetic installed-package gate body."""\n',
        "src/seed/__main__.py": (
            "def main() -> None:\n"
            '    print("Seed")\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n"
        ),
        "src/seed/identity.yaml": (
            "name: Seed\n"
            "kind: agent\n"
            "role: test_agent\n"
            "generation: 1\n"
            "ancestor: Origin\n"
            "mission: >\n"
            "  Exercise an installed Genesis package.\n"
            "skills:\n"
            "  - name: verify\n"
            "    path: src/seed\n"
        ),
        "tests/test_seed_identity.py": (
            "from pathlib import Path\n"
            "import unittest\n\n"
            "ROOT = Path(__file__).resolve().parents[1]\n\n"
            "class SeedIdentityTests(unittest.TestCase):\n"
            "    def test_identity(self) -> None:\n"
            "        identity = (ROOT / 'src' / 'seed' / 'identity.yaml').read_text()\n"
            "        self.assertIn('name: Seed', identity)\n"
        ),
    }
    for relative, text in files.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    source.joinpath("bin", "seed").chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Genesis Installed Gate",
            "-c",
            "user.email=genesis-installed@our-ark.local",
            "commit",
            "-qm",
            "Create synthetic source",
        ],
        cwd=source,
        check=True,
    )


if __name__ == "__main__":
    raise SystemExit(main())
