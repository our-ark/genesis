from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from genesis.creator import (
    GenesisError,
    _cache_root,
    _clone_failure_message,
    _sanitize_repo_url,
    create_agent,
    inspect_source,
    recycle_agent,
)
from genesis.cli import _print_source_inspection


_PUBLIC_FIXTURE_TEMP: tempfile.TemporaryDirectory[str] | None = None


class GenesisCreatorTests(unittest.TestCase):
    def test_observes_both_birth_gates_and_exact_staged_trees(self) -> None:
        observations = []
        with tempfile.TemporaryDirectory() as directory:
            result = create_agent(
                name="eve", ancestor="adam", mission="Observed birth.",
                repo=Path(directory) / "eve", source=_adam_source(),
                validation_observer=observations.append,
            )
            self.assertEqual([item.phase for item in observations], ["body", "provenance"])
            self.assertEqual(observations[0].staged_tree_sha,
                             _git_head(result.repo, result.birth_commit_sha + "^{tree}"))
            self.assertEqual(observations[1].staged_tree_sha,
                             _git_head(result.repo, "HEAD^{tree}"))
        for item in observations:
            self.assertEqual(item.returncode, 0)
            self.assertIn("Ran ", item.stderr)
            self.assertIn("OK", item.stderr)
            self.assertEqual(item.command[0], sys.executable)
            self.assertGreaterEqual(item.elapsed_seconds, 0)

    def test_creates_body_yaml_descendant_from_modern_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            source = workspace / "adam-modern"
            repo = workspace / "eve"
            _clone_adam_source(source)
            legacy = source / "src" / "adam" / "identity.yaml"
            body = source / "src" / "adam" / "body.yaml"
            legacy.rename(body)
            source_test = source / "tests" / "test_adam_identity.py"
            source_test.write_text(
                source_test.read_text(encoding="utf-8").replace(
                    "identity.yaml",
                    "body.yaml",
                ),
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "-A"], cwd=source, check=True)
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Genesis Test",
                    "-c",
                    "user.email=genesis-test@our-ark.local",
                    "commit",
                    "-qm",
                    "Migrate body contract",
                ],
                cwd=source,
                check=True,
            )

            create_agent(
                name="eve",
                ancestor="adam",
                mission="A modern body-contract descendant.",
                repo=repo,
                source=source,
            )

            rendered = (repo / "src" / "eve" / "body.yaml").read_text(
                encoding="utf-8"
            )
            legacy_exists = (repo / "src" / "eve" / "identity.yaml").exists()

        self.assertFalse(legacy_exists)
        self.assertIn("body_file: src/eve/body.yaml", rendered)

    def test_creates_agent_repo_from_adam(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "eve"
            expected_parent_commit = _git_head(_adam_source())

            result = create_agent(
                name="eve",
                ancestor="adam",
                mission="A descendant agent for testing Genesis.",
                repo=repo,
                source=_adam_source(),
            )

            self.assertEqual(result.name, "Eve")
            self.assertEqual(result.package, "eve")
            self.assertEqual(result.ancestor, "Adam")
            self.assertTrue((repo / ".genesis-agent").exists())
            self.assertTrue((repo / "bin" / "eve").exists())
            self.assertTrue((repo / "src" / "eve" / "identity.yaml").exists())
            self.assertTrue((repo / "tests" / "test_eve_identity.py").exists())
            self.assertTrue((repo / ".agent" / "lineage.yaml").exists())

            identity = (repo / "src" / "eve" / "identity.yaml").read_text(encoding="utf-8")
            self.assertIn("name: Eve", identity)
            self.assertIn("ancestor: Adam", identity)
            self.assertEqual(identity.count("ancestor:"), 1)
            self.assertIn("source_path: src/eve", identity)
            self.assertNotIn("source_path: src/adam", identity)
            self.assertIn("- name: learn", identity)
            self.assertIn(
                "Treat code as body and repository history as lineage.",
                identity,
            )
            self.assertNotIn("Git history as lineage", identity)

            package_init = (repo / "src" / "eve" / "__init__.py").read_text(
                encoding="utf-8"
            )
            self.assertIn("Eve, a Genesis-born agent.", package_init)
            self.assertNotIn("the first Genesis-born agent", package_init)

            lineage = (repo / ".agent" / "lineage.yaml").read_text(encoding="utf-8")
            self.assertIn("name: Adam", lineage)
            self.assertIn("repo: https://github.com/our-ark/public-seed", lineage)
            self.assertIn(f"commit_at_birth: {expected_parent_commit}", lineage)
            self.assertIn(f"birth_commit: {result.birth_commit_sha}", lineage)
            self.assertEqual(result.parent_commit_sha, expected_parent_commit)
            self.assertEqual(_git_head(repo, "HEAD^"), result.birth_commit_sha)
            self.assertTrue(_git_head(repo).startswith(result.commit_sha))

            launcher = (repo / "bin" / "eve").read_text(encoding="utf-8")
            self.assertIn("-m eve", launcher)
            self.assertNotIn("python3 -m adam", launcher)

            test_result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                cwd=repo,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(test_result.returncode, 0, test_result.stderr)

    def test_creates_agent_repo_from_any_agent_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            eve_repo = Path(directory) / "eve"
            noah_repo = Path(directory) / "noah"

            create_agent(
                name="eve",
                ancestor="adam",
                mission="A first generation descendant agent.",
                repo=eve_repo,
                source=_adam_source(),
            )
            expected_parent_commit = _git_head(eve_repo)
            result = create_agent(
                name="noah",
                ancestor="eve",
                mission="A second generation descendant agent.",
                repo=noah_repo,
                source=eve_repo,
            )

            self.assertEqual(result.name, "Noah")
            self.assertEqual(result.package, "noah")
            self.assertEqual(result.ancestor, "Eve")
            self.assertTrue((noah_repo / ".genesis-agent").exists())
            self.assertTrue((noah_repo / "bin" / "noah").exists())
            self.assertTrue((noah_repo / "src" / "noah" / "identity.yaml").exists())
            self.assertTrue((noah_repo / "tests" / "test_noah_identity.py").exists())
            self.assertTrue((noah_repo / ".agent" / "lineage.yaml").exists())

            identity = (noah_repo / "src" / "noah" / "identity.yaml").read_text(encoding="utf-8")
            self.assertIn("name: Noah", identity)
            self.assertIn("generation: 3", identity)
            self.assertIn("ancestor: Eve", identity)
            self.assertIn("source_path: src/noah", identity)
            self.assertNotIn("source_path: src/eve", identity)

            lineage = (noah_repo / ".agent" / "lineage.yaml").read_text(encoding="utf-8")
            self.assertIn("name: Eve", lineage)
            self.assertIn(f"commit_at_birth: {expected_parent_commit}", lineage)
            self.assertIn(f"birth_commit: {result.birth_commit_sha}", lineage)
            self.assertEqual(result.parent_commit_sha, expected_parent_commit)

            lineage_core = (noah_repo / "src" / "noah" / "lineage" / "core.py").read_text(
                encoding="utf-8"
            )
            self.assertIn("reversed(chain)", lineage_core)
            self.assertNotIn("rnoahrsed", lineage_core)

            test_result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                cwd=noah_repo,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(test_result.returncode, 0, test_result.stderr)

    def test_create_refuses_non_empty_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "adam"
            repo.mkdir()
            (repo / "README.md").write_text("occupied", encoding="utf-8")

            with self.assertRaisesRegex(GenesisError, "not empty"):
                create_agent("eve", "adam", "Mission.", repo, source=_adam_source())

    def test_create_allows_empty_target_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "adam"
            repo.mkdir()

            result = create_agent("eve", "adam", "Mission.", repo, source=_adam_source())

            self.assertEqual(result.name, "Eve")
            self.assertTrue((repo / ".genesis-agent").exists())

    def test_recycle_deletes_marked_agent_repo(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "adam"
            result = create_agent("eve", "adam", "Mission.", repo, source=_adam_source())

            preview = recycle_agent(repo, dry_run=True)
            self.assertFalse(preview.deleted)
            self.assertTrue(repo.exists())

            recycled = recycle_agent(repo, confirmed=True)

            self.assertEqual(recycled.name, result.name)
            self.assertTrue(recycled.deleted)
            self.assertFalse(repo.exists())

    def test_recycle_refuses_unmarked_repo(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "not-agent"
            repo.mkdir()
            self.addCleanup(lambda: shutil.rmtree(repo, ignore_errors=True))

            with self.assertRaisesRegex(GenesisError, "marker not found"):
                recycle_agent(repo, confirmed=True)

    def test_create_refuses_mismatched_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "eve"
            with self.assertRaisesRegex(GenesisError, "contains Adam"):
                create_agent("eve", "other", "Mission.", repo, source=_adam_source())

    def test_clone_failure_message_is_generic_for_explicit_private_source(self) -> None:
        message = _clone_failure_message(
            "https://example.invalid/private-agent.git",
            "private-agent",
            "Repository not found.",
            "",
        )

        self.assertEqual(
            message,
            "Could not clone source repo "
            "https://example.invalid/private-agent.git: Repository not found.",
        )

    def test_remote_creation_requires_trust_and_pinned_ref(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "eve"
            remote = "https://example.invalid/seed.git"

            with self.assertRaisesRegex(GenesisError, "Remote source bodies"):
                create_agent(
                    "eve",
                    "adam",
                    "Mission.",
                    repo,
                    source=remote,
                    source_ref="v1.0.0",
                )

            with self.assertRaisesRegex(GenesisError, "full commit SHA"):
                create_agent(
                    "eve",
                    "adam",
                    "Mission.",
                    repo,
                    source=remote,
                    trust_source=True,
                )

            with self.assertRaisesRegex(GenesisError, "release tags are movable"):
                create_agent(
                    "eve",
                    "adam",
                    "Mission.",
                    repo,
                    source=remote,
                    source_ref="v1.0.0",
                    trust_source=True,
                )

    def test_cache_root_honors_explicit_writable_location(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            expected = Path(directory).resolve()
            with patch.dict(
                os.environ,
                {"GENESIS_CACHE_DIR": str(expected)},
                clear=False,
            ):
                self.assertEqual(_cache_root(), expected)

    def test_clone_failure_message_redacts_source_credentials(self) -> None:
        source = "https://oauth2:secret@example.invalid/seed.git"
        message = _clone_failure_message(
            source,
            "seed",
            f"fatal: repository {source} not found",
            "",
        )

        self.assertNotIn("secret", message)
        self.assertIn("https://example.invalid/seed.git", message)

    def test_create_ignores_untracked_source_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            pycache = source / "src" / "adam" / "__pycache__"
            pycache.mkdir()
            pycache.joinpath("identity.cpython-312.pyc").write_bytes(b"\xcb\x00bytecode")
            source.joinpath("src", "adam", "untracked.py").write_text(
                "UNTRACKED = True\n",
                encoding="utf-8",
            )
            imposter = source / "src" / "imposter"
            imposter.mkdir()
            imposter.joinpath("identity.yaml").write_text(
                "name: Imposter\ngeneration: 99\n",
                encoding="utf-8",
            )

            create_agent(
                name="eve",
                ancestor="adam",
                mission="A descendant that ignores source worktree artifacts.",
                repo=repo,
                source=source,
            )

            self.assertFalse((repo / "src" / "eve" / "__pycache__").exists())
            self.assertFalse((repo / "src" / "eve" / "untracked.py").exists())
            tracked = subprocess.run(
                ["git", "ls-files"],
                cwd=repo,
                text=True,
                capture_output=True,
                check=True,
            ).stdout.splitlines()
            self.assertNotIn("src/eve/untracked.py", tracked)
            self.assertFalse(any(path.endswith(".pyc") for path in tracked))

    def test_create_validates_inherited_tests_before_birth_commit(self) -> None:
        observations = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            failing_test = source / "tests" / "test_adam_birth_failure.py"
            failing_test.write_text(
                "\n".join(
                    [
                        "import unittest",
                        "",
                        "",
                        "class AdamBirthFailureTests(unittest.TestCase):",
                        "    def test_birth_failure(self) -> None:",
                        '        self.fail("inherited contract failed")',
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            _commit_source_change(source, failing_test, "Add failing inherited contract")

            with self.assertRaisesRegex(GenesisError, "Pre-birth validation failed"):
                create_agent(
                    name="eve",
                    ancestor="adam",
                    mission="A descendant whose birth must be rejected.",
                    repo=repo,
                    source=source,
                    validation_observer=observations.append,
                )

            self.assertFalse(repo.exists())
            self.assertEqual(len(observations), 1)
            self.assertEqual(observations[0].phase, "body")
            self.assertNotEqual(observations[0].returncode, 0)
            self.assertIn("inherited contract failed", observations[0].stderr)

    def test_birth_removes_ignored_private_state_created_by_validation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            gitignore = source / ".gitignore"
            gitignore.write_text(
                gitignore.read_text(encoding="utf-8") + ".adam/\n",
                encoding="utf-8",
            )
            state_test = source / "tests" / "test_adam_private_state.py"
            state_test.write_text(
                "from pathlib import Path\n"
                "import unittest\n\n"
                "ROOT = Path(__file__).resolve().parents[1]\n\n"
                "class AdamPrivateStateTests(unittest.TestCase):\n"
                "    def test_writes_private_state(self) -> None:\n"
                "        path = ROOT / '.adam' / 'private.txt'\n"
                "        path.parent.mkdir(exist_ok=True)\n"
                "        path.write_text('private', encoding='utf-8')\n",
                encoding="utf-8",
            )
            _commit_source_paths(
                source,
                [gitignore, state_test],
                "Add private-state-writing validation",
            )

            create_agent("eve", "adam", "Mission.", repo, source=source)

            self.assertTrue(repo.exists())
            self.assertFalse((repo / ".eve").exists())

    def test_create_rejects_tracked_source_changes_without_a_commit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            identity = source / "src" / "adam" / "identity.yaml"
            identity.write_text(
                identity.read_text(encoding="utf-8") + "\n# uncommitted body change\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(GenesisError, "tracked changes"):
                create_agent(
                    name="eve",
                    ancestor="adam",
                    mission="A descendant whose source must be immutable.",
                    repo=repo,
                    source=source,
                )

            self.assertFalse(repo.exists())

    def test_failed_birth_preserves_preexisting_empty_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            failing_test = source / "tests" / "test_adam_birth_failure.py"
            failing_test.write_text(
                "import unittest\n\n"
                "class AdamBirthFailureTests(unittest.TestCase):\n"
                "    def test_birth_failure(self) -> None:\n"
                "        self.fail('inherited contract failed')\n",
                encoding="utf-8",
            )
            _commit_source_change(source, failing_test, "Add failing contract")
            repo.mkdir()

            with self.assertRaisesRegex(GenesisError, "Pre-birth validation failed"):
                create_agent("eve", "adam", "Mission.", repo, source=source)

            self.assertTrue(repo.is_dir())
            self.assertEqual(list(repo.iterdir()), [])

    def test_manifest_copies_launcher_helpers_and_project_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            helper = source / "bin" / "_adam-env"
            helper.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
            helper.chmod(0o755)
            _commit_source_change(source, helper, "Add launcher helper")

            create_agent("eve", "adam", "Mission.", repo, source=source)

            self.assertTrue((repo / "bin" / "_eve-env").is_file())
            project = (repo / "pyproject.toml").read_text(encoding="utf-8")
            self.assertIn('name = "eve"', project)
            manifest = (repo / "genesis.toml").read_text(encoding="utf-8")
            self.assertIn('package = "eve"', manifest)
            self.assertIn('"src/eve"', manifest)

    def test_identity_named_runtime_dependency_stays_stable_and_is_not_copied(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)

            library = (
                source
                / "libraries"
                / "adam-manager"
                / "src"
                / "adam_manager"
                / "__init__.py"
            )
            library.parent.mkdir(parents=True)
            library.write_text('CONTRACT = "adam-manager/v1"\n', encoding="utf-8")
            adapter = source / "src" / "adam" / "manager_adapter.py"
            adapter.write_text(
                "from adam_manager import CONTRACT\n",
                encoding="utf-8",
            )
            inherited_test = source / "tests" / "test_adam_shared_skill.py"
            inherited_test.write_text(
                "import unittest\n\n"
                "from adam.manager_adapter import CONTRACT\n\n"
                "class AdamSharedSkillTests(unittest.TestCase):\n"
                "    def test_contract(self) -> None:\n"
                "        self.assertEqual(CONTRACT, 'adam-manager/v1')\n",
                encoding="utf-8",
            )
            revision = "0123456789abcdef0123456789abcdef01234567"
            requirement = (
                "adam-manager @ "
                f"git+https://github.com/our-ark/adam-manager.git@{revision}"
            )
            manifest = source / "genesis.toml"
            manifest.write_text(
                manifest.read_text(encoding="utf-8")
                + "\n[[runtime_dependencies]]\n"
                + 'name = "adam-manager"\n'
                + f'requirement = "{requirement}"\n'
                + 'import_name = "adam_manager"\n'
                + 'local_source = "libraries/adam-manager/src"\n',
                encoding="utf-8",
            )
            project = source / "pyproject.toml"
            project.write_text(
                project.read_text(encoding="utf-8").replace(
                    "dependencies = []",
                    f'dependencies = ["{requirement}"]',
                ),
                encoding="utf-8",
            )
            _commit_source_paths(
                source,
                [library, adapter, inherited_test, manifest, project],
                "Add shared runtime dependency",
            )

            inspection = inspect_source(ancestor="adam", source=source)
            self.assertEqual(len(inspection.runtime_dependencies), 1)
            self.assertEqual(
                inspection.runtime_dependencies[0].requirement,
                requirement,
            )

            create_agent("eve", "adam", "Mission.", repo, source=source)

            self.assertTrue(
                (repo / "src" / "eve" / "manager_adapter.py").is_file()
            )
            self.assertTrue(
                (repo / "tests" / "test_eve_shared_skill.py").is_file()
            )
            self.assertFalse((repo / "libraries").exists())
            descendant_project = (repo / "pyproject.toml").read_text(encoding="utf-8")
            descendant_manifest = (repo / "genesis.toml").read_text(encoding="utf-8")
            self.assertIn(requirement, descendant_project)
            self.assertIn(requirement, descendant_manifest)
            self.assertIn('name = "adam-manager"', descendant_manifest)
            self.assertIn('import_name = "adam_manager"', descendant_manifest)
            self.assertNotIn('name = "eve-manager"', descendant_manifest)
            self.assertNotIn('import_name = "eve_manager"', descendant_manifest)
            adapter_text = (
                repo / "src" / "eve" / "manager_adapter.py"
            ).read_text(encoding="utf-8")
            self.assertIn("from adam_manager import CONTRACT", adapter_text)

    def test_manifest_rejects_runtime_dependency_inside_body(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "adam-source"
            _clone_adam_source(source)
            manifest = source / "genesis.toml"
            manifest.write_text(
                manifest.read_text(encoding="utf-8")
                + "\n[[runtime_dependencies]]\n"
                + 'name = "bad-library"\n'
                + 'requirement = "bad-library==1.0.0"\n'
                + 'import_name = "bad_library"\n'
                + 'local_source = "src/adam/vendor/bad_library"\n',
                encoding="utf-8",
            )
            _commit_source_change(source, manifest, "Add invalid embedded library")

            with self.assertRaisesRegex(GenesisError, "must stay outside body_paths"):
                inspect_source(ancestor="adam", source=source)

    def test_manifest_rejects_unpinned_vcs_runtime_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "adam-source"
            _clone_adam_source(source)
            manifest = source / "genesis.toml"
            manifest.write_text(
                manifest.read_text(encoding="utf-8")
                + "\n[[runtime_dependencies]]\n"
                + 'name = "floating-library"\n'
                + 'requirement = "floating-library @ '
                + 'git+https://github.com/our-ark/enoch.git@main"\n'
                + 'import_name = "floating_library"\n',
                encoding="utf-8",
            )
            _commit_source_change(source, manifest, "Add floating dependency")

            with self.assertRaisesRegex(GenesisError, "full VCS commit"):
                inspect_source(ancestor="adam", source=source)

    def test_manifest_rejects_wildcard_runtime_dependency_version(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "adam-source"
            _clone_adam_source(source)
            manifest = source / "genesis.toml"
            manifest.write_text(
                manifest.read_text(encoding="utf-8")
                + "\n[[runtime_dependencies]]\n"
                + 'name = "floating-library"\n'
                + 'requirement = "floating-library==1.*"\n'
                + 'import_name = "floating_library"\n',
                encoding="utf-8",
            )
            _commit_source_change(source, manifest, "Add wildcard dependency")

            with self.assertRaisesRegex(GenesisError, "exact version"):
                inspect_source(ancestor="adam", source=source)

    def test_legacy_source_is_upgraded_to_explicit_body_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            subprocess.run(
                ["git", "rm", "-q", "genesis.toml"],
                cwd=source,
                check=True,
            )
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Genesis Test",
                    "-c",
                    "user.email=genesis-test@our-ark.local",
                    "commit",
                    "-qm",
                    "Make source legacy-compatible",
                ],
                cwd=source,
                check=True,
            )

            create_agent("eve", "adam", "Mission.", repo, source=source)

            manifest = (repo / "genesis.toml").read_text(encoding="utf-8")
            self.assertIn("schema_version = 1", manifest)
            self.assertIn('package = "eve"', manifest)
            self.assertIn('"src/eve"', manifest)
            self.assertIn(
                'validation = ["-m", "unittest", "discover", "-s", "tests"]',
                manifest,
            )

    def test_multiline_mission_remains_inside_yaml_block(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "eve"
            create_agent(
                "eve",
                "adam",
                "First line.\nprinciples:\n  - This remains mission text.",
                repo,
                source=_adam_source(),
            )

            identity = (repo / "src" / "eve" / "identity.yaml").read_text(
                encoding="utf-8"
            )
            self.assertIn(
                "mission: >\n"
                "  First line.\n"
                "  principles:\n"
                "    - This remains mission text.\n\n"
                "principles:\n",
                identity,
            )

    def test_multiword_input_uses_one_canonical_code_identity(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "my-agent"
            result = create_agent(
                "my-agent",
                "adam",
                "Mission.",
                repo,
                source=_adam_source(),
            )

            self.assertEqual(result.name, "Myagent")
            self.assertEqual(result.package, "myagent")
            self.assertTrue((repo / "bin" / "myagent").is_file())
            self.assertTrue((repo / "src" / "myagent").is_dir())
            self.assertTrue(
                (repo / "tests" / "test_myagent_identity.py").is_file()
            )

    def test_lineage_remote_url_redacts_credentials_and_query(self) -> None:
        self.assertEqual(
            _sanitize_repo_url(
                "https://oauth2:secret-token@github.com/our-ark/enoch.git?x=1#frag"
            ),
            "https://github.com/our-ark/enoch.git",
        )

    def test_local_source_ref_must_match_head(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "adam-source"
            repo = root / "eve"
            _clone_adam_source(source)
            requested = _git_head(source)
            change = source / "src" / "adam" / "newer.py"
            change.write_text("NEWER = True\n", encoding="utf-8")
            _commit_source_change(source, change, "Advance source")

            with self.assertRaisesRegex(GenesisError, "does not match requested ref"):
                create_agent(
                    "eve",
                    "adam",
                    "Mission.",
                    repo,
                    source=source,
                    source_ref=requested,
                )

    def test_inspect_source_reports_manifest_without_creating_agent(self) -> None:
        inspection = inspect_source(
            ancestor="adam",
            source=_adam_source(),
            source_ref="HEAD",
        )

        self.assertEqual(inspection.name, "Adam")
        self.assertEqual(inspection.manifest_schema, 1)
        self.assertIn(Path("genesis.toml"), inspection.body_files)
        self.assertEqual(
            inspection.validation_args,
            ("-m", "unittest", "discover", "-s", "tests"),
        )
        self.assertEqual(inspection.runtime_dependencies, ())

        output = StringIO()
        with redirect_stdout(output):
            _print_source_inspection(inspection)
        rendered = output.getvalue()
        self.assertIn(f"Materialized checkout: {inspection.root}", rendered)
        self.assertIn("- genesis.toml", rendered)
        self.assertIn("Runtime dependencies: none", rendered)

    def test_untracked_body_manifest_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "adam-source"
            _clone_adam_source(source)
            subprocess.run(
                ["git", "rm", "-q", "genesis.toml"],
                cwd=source,
                check=True,
            )
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Genesis Test",
                    "-c",
                    "user.email=genesis-test@our-ark.local",
                    "commit",
                    "-qm",
                    "Remove tracked manifest",
                ],
                cwd=source,
                check=True,
            )
            (source / "genesis.toml").write_text(
                "schema_version = 1\npackage = \"adam\"\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(GenesisError, "exists but is not Git-tracked"):
                inspect_source(ancestor="adam", source=source)

    def test_recycle_requires_confirmation_and_agent_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "eve"
            create_agent("eve", "adam", "Mission.", repo, source=_adam_source())

            with self.assertRaisesRegex(GenesisError, "explicit confirmation"):
                recycle_agent(repo)

            (repo / ".agent" / "lineage.yaml").unlink()
            with self.assertRaisesRegex(GenesisError, "missing agent evidence"):
                recycle_agent(repo, confirmed=True)


def _adam_source() -> Path:
    global _PUBLIC_FIXTURE_TEMP
    if _PUBLIC_FIXTURE_TEMP is None:
        _PUBLIC_FIXTURE_TEMP = tempfile.TemporaryDirectory(
            prefix="genesis-public-seed-"
        )
        source = Path(_PUBLIC_FIXTURE_TEMP.name) / "adam"
        _create_public_seed_source(source)
    else:
        source = Path(_PUBLIC_FIXTURE_TEMP.name) / "adam"
    return source


def _create_public_seed_source(source: Path) -> None:
    files = {
        ".gitignore": "__pycache__/\n*.pyc\n",
        "bin/adam": (
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            'ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"\n'
            'PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" '
            "python3 -m adam \"$@\"\n"
        ),
        "genesis.toml": (
            "schema_version = 1\n"
            'package = "adam"\n'
            'body_paths = [".gitignore", "bin", "pyproject.toml", '
            '"src/adam", "tests"]\n'
            'validation = ["-m", "unittest", "discover", "-s", "tests"]\n'
        ),
        "pyproject.toml": (
            "[project]\n"
            'name = "adam"\n'
            'version = "0.1.0"\n'
            'requires-python = ">=3.11"\n'
            "dependencies = []\n\n"
            "[project.scripts]\n"
            'adam = "adam.__main__:main"\n\n'
            "[build-system]\n"
            'requires = ["setuptools>=68"]\n'
            'build-backend = "setuptools.build_meta"\n\n'
            "[tool.setuptools.packages.find]\n"
            'where = ["src"]\n'
        ),
        "src/adam/__init__.py": '"""Adam, the first Genesis-born agent."""\n',
        "src/adam/__main__.py": (
            "def main() -> None:\n"
            '    print("Adam test seed")\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n"
        ),
        "src/adam/identity.yaml": (
            "name: Adam\n"
            "kind: agent\n"
            "role: ancestor_agent\n"
            "generation: 1\n"
            "ancestor: Lucy\n"
            "mission: >\n"
            "  Public synthetic seed used only by Genesis tests.\n"
            "skills:\n"
            "  - name: learn\n"
            "    path: src/adam/skills/learn\n"
        ),
        "src/adam/lineage/__init__.py": "",
        "src/adam/lineage/core.py": (
            "def newest_first(chain: list[str]) -> list[str]:\n"
            "    return list(reversed(chain))\n"
        ),
        "tests/test_adam_identity.py": (
            "from pathlib import Path\n"
            "import unittest\n\n"
            "ROOT = Path(__file__).resolve().parents[1]\n\n"
            "class AdamIdentityTests(unittest.TestCase):\n"
            "    def test_identity_body(self) -> None:\n"
            "        identity = (ROOT / 'src' / 'adam' / 'identity.yaml').read_text("
            "encoding='utf-8')\n"
            "        self.assertIn('name: Adam', identity)\n"
            "        self.assertIn('role: ancestor_agent', identity)\n\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        ),
    }
    for relative, text in files.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (source / "bin" / "adam").chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", "https://github.com/our-ark/public-seed.git"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Genesis Test",
            "-c",
            "user.email=genesis-test@our-ark.local",
            "commit",
            "-qm",
            "Create public synthetic seed",
        ],
        cwd=source,
        check=True,
    )


def _clone_adam_source(target: Path) -> None:
    result = subprocess.run(
        ["git", "clone", "--quiet", "--no-hardlinks", str(_adam_source()), str(target)],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())


def _commit_source_change(source: Path, path: Path, message: str) -> None:
    _commit_source_paths(source, [path], message)


def _commit_source_paths(
    source: Path,
    paths: list[Path],
    message: str,
) -> None:
    relatives = [path.relative_to(source).as_posix() for path in paths]
    subprocess.run(
        ["git", "add", *relatives],
        cwd=source,
        text=True,
        capture_output=True,
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Genesis Test",
            "-c",
            "user.email=genesis-test@our-ark.local",
            "commit",
            "-m",
            message,
        ],
        cwd=source,
        text=True,
        capture_output=True,
        check=True,
    )


def _git_head(repo: Path, revision: str = "HEAD") -> str:
    return subprocess.run(
        ["git", "rev-parse", revision],
        cwd=repo,
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()


if __name__ == "__main__":
    unittest.main()
