from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from genesis.cli import main
from genesis.creator import GenesisError
from genesis.extension import (
    AGENT_EXTENSION_API_VERSION,
    STABLE_ENOCH_COMMIT,
    STABLE_ENOCH_VERSION,
    create_extension_package,
)


class GenesisExtensionTests(unittest.TestCase):
    def test_creates_independently_packaged_agent_extension(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "project-manager"

            result = create_extension_package(
                "project-manager",
                repo=repo,
                description="manage project graphs",
                command="project",
                help_heading="Communication & collaboration",
            )

            self.assertEqual(result.name, "project-manager")
            self.assertEqual(result.package, "project_manager")
            self.assertEqual(result.command, "project")
            self.assertEqual(result.api_version, AGENT_EXTENSION_API_VERSION)
            self.assertEqual(result.enoch_version, STABLE_ENOCH_VERSION)
            self.assertEqual(result.enoch_commit, STABLE_ENOCH_COMMIT)
            self.assertFalse(result.dry_run)
            self.assertEqual(
                set(result.files),
                {
                    Path("README.md"),
                    Path("agent-extension.toml"),
                    Path("pyproject.toml"),
                    Path("src/project_manager/__init__.py"),
                    Path("src/project_manager/extension.py"),
                    Path("tests/test_project_manager_extension.py"),
                },
            )
            self.assertTrue(all((repo / path).is_file() for path in result.files))

            project = tomllib.loads(
                repo.joinpath("pyproject.toml").read_text(encoding="utf-8")
            )
            self.assertEqual(project["project"]["name"], "project-manager")
            self.assertEqual(
                project["project"]["entry-points"]["our_ark.extensions"],
                {
                    "project-manager": (
                        "project_manager.extension:create_extension"
                    )
                },
            )
            self.assertEqual(
                project["project"]["dependencies"],
                [
                    "enoch @ git+https://github.com/our-ark/enoch.git@"
                    + STABLE_ENOCH_COMMIT
                ],
            )

            manifest = tomllib.loads(
                repo.joinpath("agent-extension.toml").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["kind"], "agent-extension")
            self.assertEqual(
                manifest["api_version"],
                AGENT_EXTENSION_API_VERSION,
            )
            self.assertEqual(manifest["host_version"], STABLE_ENOCH_VERSION)
            self.assertEqual(manifest["host_commit"], STABLE_ENOCH_COMMIT)
            self.assertEqual(manifest["command"], "project")

            source = repo.joinpath(
                "src", "project_manager", "extension.py"
            ).read_text(encoding="utf-8")
            self.assertIn("from enoch.extensions import (", source)
            self.assertIn("context.enqueue_task(", source)
            self.assertNotIn("EnochApplication", source)
            self.assertNotIn("LocalWorkflowEngine", source)

            conformance = repo.joinpath(
                "tests", "test_project_manager_extension.py"
            ).read_text(encoding="utf-8")
            self.assertIn("AgentExtensionConformanceMixin", conformance)
            self.assertIn("ExtensionCommandCase", conformance)

    def test_default_command_is_derived_from_extension_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = create_extension_package(
                "research_tools",
                repo=Path(directory) / "research-tools",
                description="research a bounded question",
            )

            self.assertEqual(result.command, "research-tools")

    def test_custom_enoch_commit_is_recorded_without_claiming_a_release(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            custom_commit = "a" * 40
            result = create_extension_package(
                "research",
                repo=Path(directory) / "research",
                description="research a bounded question",
                enoch_ref=custom_commit,
            )

            self.assertEqual(result.enoch_version, "custom")
            manifest = tomllib.loads(
                result.repo.joinpath("agent-extension.toml").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(manifest["host_version"], "custom")
            self.assertEqual(manifest["host_commit"], custom_commit)
            self.assertIn(
                f"enoch.git@{custom_commit}",
                result.repo.joinpath("pyproject.toml").read_text(encoding="utf-8"),
            )

    def test_dry_run_reports_files_without_writing_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "research"

            result = create_extension_package(
                "research",
                repo=repo,
                description="research a bounded question",
                dry_run=True,
            )

            self.assertTrue(result.dry_run)
            self.assertFalse(repo.exists())
            self.assertIn(Path("agent-extension.toml"), result.files)

    def test_refuses_non_empty_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "research"
            repo.mkdir()
            repo.joinpath("notes.txt").write_text("mine", encoding="utf-8")

            with self.assertRaisesRegex(GenesisError, "not empty"):
                create_extension_package(
                    "research",
                    repo=repo,
                    description="research a bounded question",
                )

            self.assertEqual(
                repo.joinpath("notes.txt").read_text(encoding="utf-8"),
                "mine",
            )

    def test_failed_generation_preserves_preexisting_empty_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "research"
            repo.mkdir()

            with (
                patch(
                    "genesis.extension._validate_generated_extension",
                    side_effect=GenesisError("synthetic validation failure"),
                ),
                self.assertRaisesRegex(GenesisError, "synthetic validation failure"),
            ):
                create_extension_package(
                    "research",
                    repo=repo,
                    description="research a bounded question",
                )

            self.assertTrue(repo.is_dir())
            self.assertEqual(tuple(repo.iterdir()), ())

    def test_validates_extension_contract_inputs(self) -> None:
        cases = (
            (
                {"name": "9research", "description": "research work"},
                "name must start with a letter",
            ),
            (
                {
                    "name": "research",
                    "description": "research work",
                    "command": "9research",
                },
                "command must start with a letter",
            ),
            (
                {"name": "research", "description": ""},
                "description cannot be empty",
            ),
            (
                {
                    "name": "research",
                    "description": "research work",
                    "help_heading": "line one\nline two",
                },
                "Help heading must be one line",
            ),
            (
                {
                    "name": "research",
                    "description": "research work",
                    "enoch_ref": "v0.4.0",
                },
                "full 40- or 64-character",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, (arguments, message) in enumerate(cases):
                with self.subTest(arguments=arguments):
                    with self.assertRaisesRegex(GenesisError, message):
                        create_extension_package(
                            repo=root / f"case-{index}",
                            **arguments,
                        )

    def test_cli_extend_dry_run_is_readable_and_non_mutating(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "research"
            output = StringIO()
            with (
                patch(
                    "sys.argv",
                    [
                        "genesis",
                        "extend",
                        "research",
                        "--repo",
                        str(repo),
                        "--description",
                        "research a bounded question",
                        "--command",
                        "research",
                        "--dry-run",
                    ],
                ),
                redirect_stdout(output),
            ):
                main()

            rendered = output.getvalue()
            self.assertIn("Would create agent extension research.", rendered)
            self.assertIn("Command: /research", rendered)
            self.assertIn("Agent Extension API: 1", rendered)
            self.assertIn(f"Enoch: {STABLE_ENOCH_VERSION}", rendered)
            self.assertIn("Dry run only", rendered)
            self.assertFalse(repo.exists())


if __name__ == "__main__":
    unittest.main()
