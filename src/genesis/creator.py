from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from typing import Callable, Iterator
from urllib.parse import SplitResult, urlsplit, urlunsplit


DEFAULT_ANCESTOR = "enoch"
DEFAULT_ENOCH_REMOTE = "https://github.com/our-ark/enoch.git"
KNOWN_ANCESTOR_REMOTES = {
    "enoch": DEFAULT_ENOCH_REMOTE,
}
BODY_MANIFEST_PATH = Path("genesis.toml")
DEFAULT_VALIDATION_ARGS = ("-m", "unittest", "discover", "-s", "tests")
PRELOADED_DEPENDENCY_PATHS_ENV = "OUR_ARK_RUNTIME_DEPENDENCY_PATHS"
PINNED_VCS_REVISION = re.compile(r"@[0-9a-fA-F]{40}(?=#|$)")
FULL_COMMIT_SHA = re.compile(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})")
EXACT_PACKAGE_REQUIREMENT = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.-]*"
    r"(?:\[[A-Za-z0-9_.-]+(?:,[A-Za-z0-9_.-]+)*\])?"
    r"\s*==\s*[A-Za-z0-9][A-Za-z0-9_.!+-]*"
)


class GenesisError(RuntimeError):
    pass


@dataclass(frozen=True)
class BirthValidation:
    """An observed validation command, not an assertion that birth was accepted."""

    phase: str
    staged_tree_sha: str
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    elapsed_seconds: float


@dataclass(frozen=True)
class CreateResult:
    name: str
    package: str
    ancestor: str
    repo: Path
    launcher: Path
    commit_sha: str
    parent_commit_sha: str
    birth_commit_sha: str


@dataclass(frozen=True)
class RuntimeDependency:
    name: str
    requirement: str
    import_name: str
    local_source: Path | None = None


@dataclass(frozen=True)
class BodyManifest:
    schema_version: int
    package: str
    body_paths: tuple[Path, ...]
    validation_args: tuple[str, ...]
    runtime_dependencies: tuple[RuntimeDependency, ...] = ()


@dataclass(frozen=True)
class SourceAgent:
    package: str
    name: str
    generation: int
    root: Path
    body_text: str
    body_path: Path
    manifest: BodyManifest | None


@dataclass(frozen=True)
class RecycleResult:
    name: str
    repo: Path
    deleted: bool


@dataclass(frozen=True)
class SourceInspection:
    name: str
    package: str
    generation: int
    root: Path
    commit_sha: str
    manifest_schema: int | None
    body_files: tuple[Path, ...]
    validation_args: tuple[str, ...]
    runtime_dependencies: tuple[RuntimeDependency, ...]


def create_agent(
    name: str,
    ancestor: str = DEFAULT_ANCESTOR,
    mission: str = "",
    repo: Path | None = None,
    source: Path | str | None = None,
    source_ref: str | None = None,
    trust_source: bool = False,
    validation_observer: Callable[[BirthValidation], None] | None = None,
) -> CreateResult:
    if repo is None:
        raise GenesisError("Target repo is required.")
    display_name = _display_name(name)
    package = _package_name(name)
    ancestor_package = _package_name(ancestor)
    if not mission.strip():
        raise GenesisError("Mission cannot be empty.")

    repo = repo.expanduser().resolve()
    _ensure_empty_target(repo)

    source_root = _resolve_ancestor_source(
        source,
        ancestor_package,
        source_ref=source_ref,
        allow_untrusted_remote=trust_source,
        require_remote_ref=True,
    )
    source_agent = _inspect_source_agent(source_root)
    if source_agent.package != ancestor_package:
        raise GenesisError(
            f"Source repo contains {source_agent.name}, but --from requested {_display_name(ancestor)}."
        )
    parent_commit_sha = _source_commit_at_birth(source_agent.root)
    ancestor_name = source_agent.name
    generation = source_agent.generation + 1
    copy_manifest = _source_copy_manifest(source_agent)
    validation_args = _transformed_validation_args(
        source_agent,
        package,
        display_name,
    )

    repo.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(
        tempfile.mkdtemp(
            prefix=f".{repo.name}.genesis-",
            dir=repo.parent,
        )
    )
    staging = staging_root / repo.name
    staging.mkdir()
    target_existed = repo.exists()
    try:
        _copy_agent_body(
            source_agent,
            staging,
            package,
            display_name,
            ancestor_name,
            generation,
            copy_manifest,
        )
        _write_body(
            staging,
            source_agent,
            package,
            display_name,
            ancestor_name,
            generation,
            mission.strip(),
        )
        _write_lineage(staging, ancestor_name, source_agent, parent_commit_sha)
        _write_readme(staging, display_name, ancestor_name, mission.strip())
        if not staging.joinpath("pyproject.toml").exists():
            _write_pyproject(
                staging,
                package,
                display_name,
                source_agent.body_path.name,
            )
        if not staging.joinpath(BODY_MANIFEST_PATH).exists():
            _write_body_manifest(staging, package, validation_args)
        _write_marker(staging, display_name, ancestor_name)
        with _runtime_dependency_python_paths(source_agent) as dependency_paths:
            birth_commit_sha = _init_git(
                staging,
                ancestor_name,
                display_name,
                validation_args,
                dependency_python_paths=dependency_paths,
                validation_observer=validation_observer,
            )
        commit_sha = _git(["rev-parse", "--short", "HEAD"], staging)

        if repo.exists():
            repo.rmdir()
        staging.replace(repo)
        staging_root.rmdir()
    except BaseException:
        shutil.rmtree(staging_root, ignore_errors=True)
        if target_existed and not repo.exists():
            repo.mkdir(parents=True, exist_ok=True)
        raise

    return CreateResult(
        name=display_name,
        package=package,
        ancestor=ancestor_name,
        repo=repo,
        launcher=repo / "bin" / package,
        commit_sha=commit_sha,
        parent_commit_sha=parent_commit_sha,
        birth_commit_sha=birth_commit_sha,
    )


def inspect_source(
    *,
    ancestor: str = DEFAULT_ANCESTOR,
    source: Path | str | None = None,
    source_ref: str | None = None,
) -> SourceInspection:
    ancestor_package = _package_name(ancestor)
    source_root = _resolve_ancestor_source(
        source,
        ancestor_package,
        source_ref=source_ref,
        allow_untrusted_remote=True,
        require_remote_ref=False,
    )
    source_agent = _inspect_source_agent(source_root)
    if source_agent.package != ancestor_package:
        raise GenesisError(
            f"Source repo contains {source_agent.name}, but --from requested "
            f"{_display_name(ancestor)}."
        )
    commit_sha = _source_commit_at_birth(source_agent.root)
    body_files = tuple(
        path.relative_to(source_agent.root)
        for path in _source_copy_manifest(source_agent)
    )
    validation_args = (
        source_agent.manifest.validation_args
        if source_agent.manifest is not None
        else DEFAULT_VALIDATION_ARGS
    )
    runtime_dependencies = (
        source_agent.manifest.runtime_dependencies
        if source_agent.manifest is not None
        else ()
    )
    return SourceInspection(
        name=source_agent.name,
        package=source_agent.package,
        generation=source_agent.generation,
        root=source_agent.root,
        commit_sha=commit_sha,
        manifest_schema=(
            source_agent.manifest.schema_version
            if source_agent.manifest is not None
            else None
        ),
        body_files=body_files,
        validation_args=validation_args,
        runtime_dependencies=runtime_dependencies,
    )


def recycle_agent(
    repo: Path,
    *,
    confirmed: bool = False,
    dry_run: bool = False,
) -> RecycleResult:
    repo = repo.expanduser().resolve()
    name = _validate_recyclable_repo(repo)
    if dry_run:
        return RecycleResult(name=name, repo=repo, deleted=False)
    if not confirmed:
        raise GenesisError(
            f"Refusing to recycle {repo} without explicit confirmation. "
            "Pass --yes after reviewing --dry-run."
        )
    shutil.rmtree(repo)
    return RecycleResult(name=name, repo=repo, deleted=True)


def _copy_agent_body(
    source_agent: SourceAgent,
    repo: Path,
    package: str,
    display_name: str,
    ancestor_name: str,
    generation: int,
    copy_manifest: tuple[Path, ...],
) -> None:
    source_root = source_agent.root
    for path in copy_manifest:
        relative = path.relative_to(source_root)
        target_relative = _transform_path(
            relative,
            source_agent.package,
            package,
        )
        _copy_transformed_file(
            path,
            repo / target_relative,
            source_agent,
            package,
            display_name,
            ancestor_name,
            generation,
        )


def _source_copy_manifest(source_agent: SourceAgent) -> tuple[Path, ...]:
    source_root = source_agent.root
    tracked = _git_tracked_files(source_root)
    body_root = Path("src") / source_agent.package
    tests_root = Path("tests")
    if source_agent.manifest is not None:
        declared_paths = set(source_agent.manifest.body_paths)
        declared_paths.add(BODY_MANIFEST_PATH)
        unmatched = [
            declared
            for declared in source_agent.manifest.body_paths
            if not any(
                relative == declared
                or _is_relative_to(relative, declared)
                for relative in tracked
            )
        ]
        if unmatched:
            rendered = ", ".join(path.as_posix() for path in unmatched)
            raise GenesisError(
                f"{BODY_MANIFEST_PATH} declares paths with no tracked files: "
                f"{rendered}"
            )
        selected = [
            relative
            for relative in tracked
            if any(
                relative == declared
                or _is_relative_to(relative, declared)
                for declared in declared_paths
            )
        ]
    else:
        allowed_files = {
            Path(".gitignore"),
            Path("bin") / source_agent.package,
            Path("bin") / f"{source_agent.package}-daemon",
            Path("bin") / f"{source_agent.package}-telegram",
        }
        selected = []
        for relative in tracked:
            if relative in allowed_files:
                selected.append(relative)
                continue
            if _is_relative_to(relative, body_root):
                selected.append(relative)
                continue
            if (
                _is_relative_to(relative, tests_root)
                and relative.name.startswith(f"test_{source_agent.package}_")
            ):
                selected.append(relative)

    required = {
        Path(".gitignore"),
        source_agent.body_path,
        Path("bin") / source_agent.package,
    }
    selected_set = set(selected)
    missing = sorted(required - selected_set, key=lambda path: path.as_posix())
    if missing:
        rendered = ", ".join(path.as_posix() for path in missing)
        raise GenesisError(f"Source repo is missing required tracked agent files: {rendered}")
    if not any(
        _is_relative_to(path, tests_root)
        and path.name.startswith(f"test_{source_agent.package}_")
        for path in selected
    ):
        raise GenesisError(
            f"Source repo has no tracked inherited tests named test_{source_agent.package}_*.py"
        )

    manifest: list[Path] = []
    for relative in sorted(selected, key=lambda path: path.as_posix()):
        source = source_root / relative
        if source.is_symlink():
            raise GenesisError(f"Tracked source file must not be a symlink: {relative.as_posix()}")
        if not source.is_file():
            raise GenesisError(f"Tracked source file is missing: {relative.as_posix()}")
        try:
            source.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise GenesisError(
                f"Tracked source file is not UTF-8 text: {relative.as_posix()}"
            ) from error
        except OSError as error:
            raise GenesisError(
                f"Could not read tracked source file {relative.as_posix()}: {error}"
            ) from error
        manifest.append(source)
    return tuple(manifest)


def _git_tracked_files(source_root: Path) -> tuple[Path, ...]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=source_root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        details = os.fsdecode(result.stderr).strip() or "git ls-files failed"
        raise GenesisError(
            f"Source agent must be a Git repository with tracked body files: {details}"
        )
    files = []
    for raw_path in result.stdout.split(b"\0"):
        if not raw_path:
            continue
        relative = Path(os.fsdecode(raw_path))
        if relative.is_absolute() or ".." in relative.parts:
            raise GenesisError(f"Invalid tracked source path: {relative}")
        files.append(relative)
    return tuple(files)


def _load_body_manifest(
    source_root: Path,
    tracked: tuple[Path, ...],
    package: str,
) -> BodyManifest | None:
    if BODY_MANIFEST_PATH not in tracked:
        if source_root.joinpath(BODY_MANIFEST_PATH).exists():
            raise GenesisError(
                f"{BODY_MANIFEST_PATH} exists but is not Git-tracked."
            )
        return None
    path = source_root / BODY_MANIFEST_PATH
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise GenesisError(f"Invalid {BODY_MANIFEST_PATH}: {error}") from error

    schema_version = data.get("schema_version")
    if schema_version != 1:
        raise GenesisError(
            f"Unsupported {BODY_MANIFEST_PATH} schema_version: {schema_version!r}"
        )
    declared_package = data.get("package")
    if declared_package != package:
        raise GenesisError(
            f"{BODY_MANIFEST_PATH} package {declared_package!r} does not match "
            f"source package {package!r}."
        )

    raw_paths = data.get("body_paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise GenesisError(
            f"{BODY_MANIFEST_PATH} must declare a non-empty body_paths array."
        )
    body_paths = tuple(
        _validated_manifest_path(value)
        for value in raw_paths
    )

    raw_validation = data.get("validation")
    if (
        not isinstance(raw_validation, list)
        or not raw_validation
        or not all(isinstance(value, str) and value for value in raw_validation)
    ):
        raise GenesisError(
            f"{BODY_MANIFEST_PATH} must declare validation as Python arguments."
        )
    runtime_dependencies = _parse_runtime_dependencies(data.get("runtime_dependencies", []))
    for dependency in runtime_dependencies:
        local_source = dependency.local_source
        if local_source is None:
            continue
        if any(
            local_source == body_path or _is_relative_to(local_source, body_path)
            for body_path in body_paths
        ):
            raise GenesisError(
                f"Runtime dependency {dependency.name} local_source must stay outside body_paths."
            )
        local_path = source_root / local_source
        if local_path.exists() and not local_path.is_dir():
            raise GenesisError(
                f"Runtime dependency {dependency.name} local_source must be a directory."
            )
        if local_path.exists() and not any(
            tracked_path == local_source or _is_relative_to(tracked_path, local_source)
            for tracked_path in tracked
        ):
            raise GenesisError(
                f"Runtime dependency {dependency.name} local_source has no Git-tracked files."
            )

    return BodyManifest(
        schema_version=schema_version,
        package=package,
        body_paths=body_paths,
        validation_args=tuple(raw_validation),
        runtime_dependencies=runtime_dependencies,
    )


def _parse_runtime_dependencies(value: object) -> tuple[RuntimeDependency, ...]:
    if value in (None, []):
        return ()
    if not isinstance(value, list):
        raise GenesisError(f"{BODY_MANIFEST_PATH} runtime_dependencies must be an array of tables.")

    dependencies = []
    for raw in value:
        if not isinstance(raw, dict):
            raise GenesisError(
                f"{BODY_MANIFEST_PATH} runtime_dependencies entries must be TOML tables."
            )
        name = str(raw.get("name") or "").strip()
        requirement = str(raw.get("requirement") or "").strip()
        import_name = str(raw.get("import_name") or "").strip()
        local_value = str(raw.get("local_source") or "").strip()
        if not name or not requirement or not import_name:
            raise GenesisError(
                f"{BODY_MANIFEST_PATH} runtime dependencies require "
                "name, requirement, and import_name."
            )
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", import_name):
            raise GenesisError(f"Unsafe runtime dependency import_name: {import_name!r}")
        if not _is_immutable_requirement(requirement):
            raise GenesisError(
                f"Runtime dependency {name} must pin an exact version or full VCS commit."
            )
        local_source = _validated_runtime_dependency_path(local_value) if local_value else None
        dependencies.append(
            RuntimeDependency(
                name=name,
                requirement=requirement,
                import_name=import_name,
                local_source=local_source,
            )
        )
    return tuple(dependencies)


def _validated_runtime_dependency_path(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or path == Path("."):
        raise GenesisError(f"Unsafe runtime dependency local_source: {value!r}")
    if path.parts[0] in {".git", ".agent"}:
        raise GenesisError(f"Protected runtime dependency local_source: {value!r}")
    return path


def _is_immutable_requirement(requirement: str) -> bool:
    if "git+" in requirement:
        return PINNED_VCS_REVISION.search(requirement) is not None
    return EXACT_PACKAGE_REQUIREMENT.fullmatch(requirement) is not None


def _validated_manifest_path(value: object) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise GenesisError(
            f"{BODY_MANIFEST_PATH} body_paths entries must be non-empty strings."
        )
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or path == Path("."):
        raise GenesisError(
            f"Unsafe {BODY_MANIFEST_PATH} body path: {value!r}"
        )
    if path.parts[0] in {".git", ".agent"}:
        raise GenesisError(
            f"{BODY_MANIFEST_PATH} cannot inherit protected path {value!r}."
        )
    return path


def _source_commit_at_birth(source_root: Path) -> str:
    status = subprocess.run(
        ["git", "status", "--porcelain=v1", "--untracked-files=no"],
        cwd=source_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if status.returncode != 0:
        details = status.stderr.strip() or status.stdout.strip() or "git status failed"
        raise GenesisError(f"Could not inspect source repository state: {details}")
    if status.stdout.strip():
        raise GenesisError(
            "Source repository has tracked changes; commit or restore them before descent "
            "so parent-at-birth provenance matches the copied body."
        )
    commit = _git(["rev-parse", "HEAD"], source_root)
    if not re.fullmatch(r"[0-9a-fA-F]{40,64}", commit):
        raise GenesisError(f"Source repository returned an invalid HEAD commit: {commit}")
    return commit.lower()


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _copy_transformed_file(
    source: Path,
    target: Path,
    source_agent: SourceAgent,
    package: str,
    display_name: str,
    ancestor_name: str,
    generation: int,
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = source.read_text(encoding="utf-8")
    target.write_text(
        _transform_file_text(source, text, source_agent, package, display_name, ancestor_name, generation),
        encoding="utf-8",
    )
    if source.stat().st_mode & 0o111:
        target.chmod(0o755)


def _transform_path(path: Path, source_package: str, package: str) -> Path:
    parts = [_replace_lower_identity_token(part, source_package, package) for part in path.parts]
    return Path(*parts)


def _transform_text(text: str, source_agent: SourceAgent, package: str, display_name: str) -> str:
    text = _replace_identity_token(
        text,
        source_agent.package.upper(),
        package.upper(),
        allow_pascal_suffix=False,
    )
    text = _replace_identity_token(
        text,
        source_agent.name,
        display_name,
        allow_pascal_suffix=True,
    )
    return _replace_lower_identity_token(text, source_agent.package, package)


def _replace_lower_identity_token(text: str, source: str, target: str) -> str:
    return _replace_identity_token(text, source, target, allow_pascal_suffix=False)


def _replace_identity_token(
    text: str,
    source: str,
    target: str,
    *,
    allow_pascal_suffix: bool,
) -> str:
    """Replace identity-bearing symbols without rewriting substrings in ordinary words.

    Underscores and punctuation delimit package-name components, so names such as
    ``seed_memory`` and ``test_seed_identity.py`` are transformed. Display names
    may also prefix PascalCase symbols such as ``SeedLineageTests``. Alphanumeric
    substrings such as the ``seed`` inside ``reseeded`` are deliberately excluded.
    """
    if not source:
        return text
    if allow_pascal_suffix:
        suffix = r"(?=$|[^a-z0-9])"
    else:
        suffix = r"(?![A-Za-z0-9])"
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(source)}{suffix}")
    return pattern.sub(lambda _match: target, text)


def _transform_file_text(
    source: Path,
    text: str,
    source_agent: SourceAgent,
    package: str,
    display_name: str,
    ancestor_name: str,
    generation: int,
) -> str:
    transformed = _transform_text(text, source_agent, package, display_name)
    if source_agent.manifest is not None:
        for dependency in source_agent.manifest.runtime_dependencies:
            for stable_value in (
                dependency.requirement,
                dependency.import_name,
                dependency.name,
            ):
                transformed_value = _transform_text(
                    stable_value,
                    source_agent,
                    package,
                    display_name,
                )
                transformed = transformed.replace(
                    transformed_value,
                    stable_value,
                )
    transformed = transformed.replace(
        "the first Genesis-born agent",
        "a Genesis-born agent",
    )
    if source.name == f"test_{source_agent.package}_identity.py":
        transformed = re.sub(r"role: [a-z_]+_agent", "role: descendant_agent", transformed)
        transformed = transformed.replace(
            '        self.assertIn("human ancestry", identity.mission)\n'
            '        self.assertIn("agent architects", identity.mission)\n',
            "        self.assertTrue(identity.mission)\n",
        )
        transformed = _replace_identity_assertion(transformed, "role", "descendant_agent")
        transformed = _replace_generation_assertion(transformed, generation)
        transformed = _replace_identity_assertion(transformed, "ancestor", ancestor_name)
    if source.name == f"test_{source_agent.package}_memory.py":
        transformed = _replace_inherited_mission_assertion(transformed)
        transformed = _replace_first_lineage_fixture_parent(transformed, package, display_name, ancestor_name)
        fixture_parent = _first_lineage_fixture_name(transformed) or ancestor_name
        transformed = _replace_expected_ancestor_in_test(
            transformed,
            "test_prompt_identity_uses_lineage_parent_before_identity_ancestor",
            fixture_parent,
        )
    if source.name == f"test_{source_agent.package}_telegram.py":
        transformed = _replace_generation_summary_assertion(transformed, generation)
        transformed = _replace_first_lineage_fixture_parent(transformed, package, display_name, ancestor_name)
        fixture_parent = _first_lineage_fixture_name(transformed) or ancestor_name
        transformed = _replace_expected_ancestor_in_test(
            transformed,
            "test_self_reports_identity_without_runtime_status",
            ancestor_name,
        )
        transformed = _replace_expected_ancestor_in_test(
            transformed,
            "test_self_uses_lineage_parent_before_identity_ancestor",
            fixture_parent,
        )
    if source.name == f"test_{source_agent.package}_cli.py":
        transformed = _replace_first_lineage_fixture_parent(transformed, package, display_name, ancestor_name)
        fixture_parent = _first_lineage_fixture_name(transformed) or ancestor_name
        transformed = _replace_expected_ancestor_in_test(
            transformed,
            "test_status_uses_lineage_parent_before_identity_ancestor",
            fixture_parent,
        )
    return transformed


def _replace_inherited_mission_assertion(text: str) -> str:
    start = text.find(
        "def test_ensure_long_term_memory_initializes_prompt_memory_without_conversation_context"
    )
    if start == -1:
        return text
    next_test = text.find("\n    def ", start + 1)
    if next_test == -1:
        next_test = len(text)
    block = text[start:next_test]
    block = re.sub(
        r'(?m)^(\s*)self\.assertIn\("Mission:[^"\n]*", prompt_memory\)$',
        r'\1self.assertIn("Mission:", prompt_memory)',
        block,
        count=1,
    )
    return text[:start] + block + text[next_test:]


def _replace_identity_assertion(text: str, field: str, expected: str) -> str:
    pattern = re.compile(rf'        self\.assertEqual\(identity\.{field}, "[^"]*"\)\n')
    return pattern.sub(f'        self.assertEqual(identity.{field}, "{expected}")\n', text)


def _replace_generation_assertion(text: str, generation: int) -> str:
    pattern = re.compile(r"        self\.assertEqual\(identity\.generation, \d+\)\n")
    return pattern.sub(f"        self.assertEqual(identity.generation, {generation})\n", text)


def _replace_generation_summary_assertion(text: str, generation: int) -> str:
    pattern = re.compile(r'        self\.assertIn\("Generation: \d+", client\.sent\[0\]\[1\]\)\n')
    return pattern.sub(f'        self.assertIn("Generation: {generation}", client.sent[0][1])\n', text)


def _replace_first_lineage_fixture_parent(text: str, package: str, display_name: str, ancestor_name: str) -> str:
    ancestor_package = _package_name(ancestor_name)
    text = text.replace(f'"  name: {display_name}"', f'"  name: {ancestor_name}"', 1)
    text = text.replace(f'"  repo: our-ark/{package}"', f'"  repo: our-ark/{ancestor_package}"', 1)
    return text


def _first_lineage_fixture_name(text: str) -> str | None:
    match = re.search(r'"\s{2}name: ([^"]+)"', text)
    return match.group(1) if match else None


def _replace_expected_ancestor_in_test(text: str, test_name: str, expected: str) -> str:
    start = text.find(f"def {test_name}")
    if start == -1:
        return text
    next_test = text.find("\n    def ", start + 1)
    if next_test == -1:
        next_test = len(text)
    block = text[start:next_test]
    block = re.sub(
        r'self\.assertIn\("Ancestor: [^"]*", ([^)]+)\)',
        rf'self.assertIn("Ancestor: {expected}", \1)',
        block,
        count=1,
    )
    return text[:start] + block + text[next_test:]


def _write_body(
    repo: Path,
    source_agent: SourceAgent,
    package: str,
    display_name: str,
    ancestor: str,
    generation: int,
    mission: str,
) -> None:
    filename = source_agent.body_path.name
    path = repo / "src" / package / filename
    body_file_key = "body_file" if filename == "body.yaml" else "identity_file"
    skills = _render_skill_index(
        source_agent.body_text,
        source_agent.package,
        package,
        source_agent.name,
        display_name,
    )
    mission_block = _indent_block(mission, 2)
    path.write_text(
        f"""name: {_yaml_scalar(display_name)}
kind: agent
role: descendant_agent
generation: {generation}
ancestor: {_yaml_scalar(ancestor)}
origin:
  ark: Our-Ark
  created_by: Genesis
  born_in_repo: local/{package}

mission: >
{mission_block}

principles:
  - Remain small enough to be understood.
  - Treat code as body and repository history as lineage.
  - Change code through direct human requests, tests, and human review.
  - Prefer fewer manual commands and more natural agency.
  - Preserve human sovereignty over agent life.
  - Build the right agents to solve the right problems.

body:
  package: {package}
  source_path: src/{package}
  {body_file_key}: src/{package}/{filename}

skills:
{skills}
""",
        encoding="utf-8",
    )


def _write_lineage(
    repo: Path,
    ancestor_name: str,
    source_agent: SourceAgent,
    parent_commit_sha: str,
) -> None:
    path = repo / ".agent" / "lineage.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    repo_value = _source_repo_value(source_agent)
    path.write_text(
        f"""schema_version: 1
parent:
  name: {_yaml_scalar(ancestor_name)}
  repo: {_yaml_scalar(repo_value)}
  branch: main
  commit_at_birth: {parent_commit_sha}
""",
        encoding="utf-8",
    )


def _write_descendant_birth_commit(repo: Path, birth_commit_sha: str) -> None:
    path = repo / ".agent" / "lineage.yaml"
    with path.open("a", encoding="utf-8") as lineage:
        lineage.write(
            f"""descendant:
  birth_commit: {birth_commit_sha}
"""
        )


def _source_repo_value(source_agent: SourceAgent) -> str:
    remote = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=source_agent.root,
        text=True,
        capture_output=True,
        check=False,
    )
    if remote.returncode == 0 and remote.stdout.strip():
        return _sanitize_repo_url(remote.stdout.strip()).removesuffix(".git")
    return f"local/{source_agent.package}"


def _sanitize_repo_url(value: str) -> str:
    value = value.strip()
    parsed = urlsplit(value)
    if parsed.scheme in {"http", "https"} and parsed.hostname:
        host = parsed.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        if parsed.port is not None:
            host = f"{host}:{parsed.port}"
        return urlunsplit(
            SplitResult(
                scheme=parsed.scheme,
                netloc=host,
                path=parsed.path,
                query="",
                fragment="",
            )
        )
    return value.split("?", 1)[0].split("#", 1)[0]


def _yaml_scalar(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_./@:+-]+", value):
        return value
    return json.dumps(value, ensure_ascii=False)


def _indent_block(value: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(f"{prefix}{line}" for line in value.splitlines())


def _write_readme(repo: Path, display_name: str, ancestor: str, mission: str) -> None:
    package = _package_name(display_name)
    repo.joinpath("README.md").write_text(
        f"""# {display_name}

{display_name} is a Genesis-created agent descended from {ancestor}.

## Mission

{mission}

## Run

```bash
bin/{package}
```

## Lineage

- created by: Genesis
- ancestor: {ancestor}
- codebase: body
- Git history: lineage
""",
        encoding="utf-8",
    )


def _write_pyproject(
    repo: Path,
    package: str,
    display_name: str,
    body_filename: str,
) -> None:
    repo.joinpath("pyproject.toml").write_text(
        f"""[project]
name = "{package}"
version = "0.1.0"
description = "{display_name} is a Genesis-created local agent."
readme = "README.md"
requires-python = ">=3.11"
dependencies = []

[project.scripts]
{package} = "{package}.cli:main"
{package}-daemon = "{package}.daemon:main"
{package}-telegram = "{package}.telegram:main"

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]

[tool.setuptools.package-data]
{package} = ["{body_filename}"]
""",
        encoding="utf-8",
    )


def _write_body_manifest(
    repo: Path,
    package: str,
    validation_args: tuple[str, ...],
) -> None:
    """Upgrade a convention-based legacy body to the explicit body contract."""
    candidate_paths = (
        ".gitignore",
        "bin",
        "pyproject.toml",
        f"src/{package}",
        "tests",
    )
    body_paths = tuple(
        path for path in candidate_paths if repo.joinpath(path).exists()
    )
    rendered_paths = "\n".join(
        f"  {json.dumps(path, ensure_ascii=False)},"
        for path in body_paths
    )
    rendered_validation = ", ".join(
        json.dumps(argument, ensure_ascii=False)
        for argument in validation_args
    )
    repo.joinpath(BODY_MANIFEST_PATH).write_text(
        f"""schema_version = 1
package = {json.dumps(package, ensure_ascii=False)}

# Only these Git-tracked paths form the inheritable software body. Runtime
# state, credentials, memories, logs, and worktree-local instance data remain
# outside the descent boundary.
body_paths = [
{rendered_paths}
]

validation = [{rendered_validation}]
""",
        encoding="utf-8",
    )


def _write_marker(repo: Path, display_name: str, ancestor: str) -> None:
    repo.joinpath(".genesis-agent").write_text(
        f"created_by=genesis\nagent_name={display_name}\nancestor={ancestor}\n",
        encoding="utf-8",
    )


def _read_marker_name(marker: Path) -> str:
    for line in marker.read_text(encoding="utf-8").splitlines():
        if line.startswith("agent_name="):
            return line.split("=", 1)[1]
    return marker.parent.name


def _validate_recyclable_repo(repo: Path) -> str:
    protected = {
        Path("/").resolve(),
        Path.home().resolve(),
        _project_root().resolve(),
    }
    if repo in protected:
        raise GenesisError(f"Refusing to recycle protected path {repo}.")
    marker = repo / ".genesis-agent"
    if not marker.is_file() or marker.is_symlink():
        raise GenesisError(
            f"Refusing to recycle {repo}: regular .genesis-agent marker not found."
        )
    marker_fields = {
        key: value
        for line in marker.read_text(encoding="utf-8").splitlines()
        if "=" in line
        for key, value in [line.split("=", 1)]
    }
    if marker_fields.get("created_by") != "genesis":
        raise GenesisError(
            f"Refusing to recycle {repo}: invalid Genesis marker."
        )
    name = marker_fields.get("agent_name", "").strip()
    if not name:
        raise GenesisError(
            f"Refusing to recycle {repo}: marker has no agent_name."
        )
    package = _package_name(name)
    body_files = (
        repo / "src" / package / "body.yaml",
        repo / "src" / package / "identity.yaml",
    )
    required = (repo / ".agent" / "lineage.yaml",)
    missing = [path.relative_to(repo).as_posix() for path in required if not path.is_file()]
    if not any(path.is_file() for path in body_files):
        missing.append(f"src/{package}/body.yaml")
    if missing:
        raise GenesisError(
            f"Refusing to recycle {repo}: missing agent evidence "
            + ", ".join(missing)
        )
    root = _git(["rev-parse", "--show-toplevel"], repo)
    if Path(root).resolve() != repo:
        raise GenesisError(
            f"Refusing to recycle {repo}: path is not the agent Git root."
        )
    return name


def _ensure_empty_target(repo: Path) -> None:
    if repo.exists() and any(repo.iterdir()):
        raise GenesisError(f"Target repo is not empty: {repo}")
    if repo.exists() and not repo.is_dir():
        raise GenesisError(f"Target path is not a directory: {repo}")


def _init_git(
    repo: Path,
    ancestor_name: str,
    display_name: str,
    validation_args: tuple[str, ...],
    *,
    dependency_python_paths: tuple[Path, ...] = (),
    validation_observer: Callable[[BirthValidation], None] | None = None,
) -> str:
    _git(["init"], repo)
    _git(["add", "."], repo)
    _validate_generated_agent(
        repo,
        validation_args,
        dependency_python_paths=dependency_python_paths,
        phase="body",
        validation_observer=validation_observer,
    )
    _clean_validation_artifacts(repo)
    _assert_birth_tree_unchanged(repo)
    _git(["commit", "-m", f"Birth {display_name} from {ancestor_name}"], repo)
    birth_commit_sha = _git(["rev-parse", "HEAD"], repo)
    _write_descendant_birth_commit(repo, birth_commit_sha)
    _git(["add", ".agent/lineage.yaml"], repo)
    _validate_generated_agent(
        repo,
        validation_args,
        dependency_python_paths=dependency_python_paths,
        phase="provenance",
        validation_observer=validation_observer,
    )
    _clean_validation_artifacts(repo)
    _assert_birth_tree_unchanged(repo)
    _git(["commit", "-m", "Record immutable birth provenance"], repo)
    return birth_commit_sha


def _validate_generated_agent(
    repo: Path,
    validation_args: tuple[str, ...],
    *,
    dependency_python_paths: tuple[Path, ...] = (),
    phase: str = "body",
    validation_observer: Callable[[BirthValidation], None] | None = None,
) -> None:
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        part
        for part in (
            str(repo / "src"),
            *(str(path) for path in dependency_python_paths),
            existing_pythonpath,
        )
        if part
    )
    if dependency_python_paths:
        environment[PRELOADED_DEPENDENCY_PATHS_ENV] = os.pathsep.join(
            str(path) for path in dependency_python_paths
        )
    else:
        environment.pop(PRELOADED_DEPENDENCY_PATHS_ENV, None)
    command = (sys.executable, *validation_args)
    staged_tree_sha = _git(["write-tree"], repo) if validation_observer else ""
    started = time.monotonic()
    result = subprocess.run(
        list(command),
        cwd=repo,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if validation_observer is not None:
        validation_observer(BirthValidation(
            phase=phase,
            staged_tree_sha=staged_tree_sha,
            command=command,
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            elapsed_seconds=round(time.monotonic() - started, 3),
        ))
    if result.returncode == 0:
        return
    details = (result.stderr.strip() or result.stdout.strip() or "Inherited tests failed.").strip()
    raise GenesisError(f"Pre-birth validation failed:\n{details}")


@contextmanager
def _runtime_dependency_python_paths(
    source_agent: SourceAgent,
) -> Iterator[tuple[Path, ...]]:
    dependencies = (
        source_agent.manifest.runtime_dependencies
        if source_agent.manifest is not None
        else ()
    )
    if not dependencies:
        yield ()
        return

    local_paths: list[Path] = []
    unresolved: list[RuntimeDependency] = []
    for dependency in dependencies:
        local = (
            source_agent.root / dependency.local_source
            if dependency.local_source is not None
            else None
        )
        if local is not None and local.is_dir():
            local_paths.append(local.resolve())
            continue
        unresolved.append(dependency)

    if not unresolved:
        yield tuple(local_paths)
        return

    with tempfile.TemporaryDirectory(prefix="genesis-runtime-dependencies-") as directory:
        target = Path(directory)
        _install_validation_dependencies(
            tuple(dependency.requirement for dependency in unresolved),
            target,
        )
        yield tuple([*local_paths, target])


def _install_validation_dependencies(
    requirements: tuple[str, ...],
    target: Path,
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-input",
            "--target",
            str(target),
            *requirements,
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode == 0:
        return
    detail = result.stderr.strip() or result.stdout.strip() or "pip install failed"
    raise GenesisError(f"Could not install runtime dependencies for birth validation: {detail}")


def _assert_birth_tree_unchanged(repo: Path) -> None:
    changed = _git(["diff", "--name-only"], repo)
    untracked = _git(["ls-files", "--others", "--exclude-standard"], repo)
    ignored = _git(
        ["ls-files", "--others", "--ignored", "--exclude-standard"],
        repo,
    )
    if not changed and not untracked and not ignored:
        return
    paths = sorted(
        {
            line.strip()
            for output in (changed, untracked, ignored)
            for line in output.splitlines()
            if line.strip()
        }
    )
    raise GenesisError(
        "Pre-birth validation modified or created repository files: "
        + ", ".join(paths)
    )


def _clean_validation_artifacts(repo: Path) -> None:
    # The staging repository starts without private instance state. Anything
    # untracked and ignored after inherited validation was created by that
    # validation, so it must not cross the fresh-state birth boundary.
    _git(["clean", "-fdX"], repo)


def _git(args: list[str], repo: Path) -> str:
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Genesis",
            "-c",
            "user.email=genesis@our-ark.local",
            *args,
        ],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise GenesisError(result.stderr.strip() or result.stdout.strip() or f"git {' '.join(args)} failed")
    return result.stdout.strip()


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _cache_root() -> Path:
    configured = os.environ.get("GENESIS_CACHE_DIR", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Caches" / "our-ark" / "genesis").resolve()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = Path(base).expanduser() if base else Path.home() / "AppData" / "Local"
        return (root / "OurArk" / "Genesis" / "Cache").resolve()
    base = os.environ.get("XDG_CACHE_HOME", "").strip()
    root = Path(base).expanduser() if base else Path.home() / ".cache"
    return (root / "our-ark" / "genesis").resolve()


def _resolve_ancestor_source(
    source: Path | str | None = None,
    ancestor_package: str = DEFAULT_ANCESTOR,
    *,
    source_ref: str | None = None,
    allow_untrusted_remote: bool = False,
    require_remote_ref: bool = False,
) -> Path:
    if source is not None:
        return _materialize_source(
            source,
            ancestor_package,
            source_ref=source_ref,
            allow_untrusted_remote=allow_untrusted_remote,
            require_remote_ref=require_remote_ref,
        )
    configured = os.environ.get("GENESIS_SOURCE")
    if configured:
        return _materialize_source(
            configured,
            ancestor_package,
            source_ref=source_ref,
            allow_untrusted_remote=allow_untrusted_remote,
            require_remote_ref=require_remote_ref,
        )
    configured = os.environ.get(
        f"GENESIS_{ancestor_package.upper()}_SOURCE"
    )
    if configured:
        return _materialize_source(
            configured,
            ancestor_package,
            source_ref=source_ref,
            allow_untrusted_remote=allow_untrusted_remote,
            require_remote_ref=require_remote_ref,
        )
    project_root = _project_root()
    adjacent = project_root.parent / ancestor_package
    if project_root.joinpath("pyproject.toml").is_file() and adjacent.exists():
        return _materialize_source(
            adjacent,
            ancestor_package,
            source_ref=source_ref,
            allow_untrusted_remote=True,
            require_remote_ref=False,
        )
    known_remote = KNOWN_ANCESTOR_REMOTES.get(ancestor_package)
    if known_remote is not None:
        return _materialize_source(
            known_remote,
            ancestor_package,
            source_ref=source_ref,
            allow_untrusted_remote=allow_untrusted_remote,
            require_remote_ref=require_remote_ref,
        )
    raise GenesisError(f"Source repo required for ancestor {_display_name(ancestor_package)}. Use --source.")


def _materialize_source(
    source: Path | str,
    cache_name: str,
    *,
    source_ref: str | None,
    allow_untrusted_remote: bool,
    require_remote_ref: bool,
) -> Path:
    source_text = str(source)
    if not _is_remote_source(source_text):
        path = Path(source_text).expanduser().resolve()
        if not path.exists():
            raise GenesisError(f"Source repo does not exist: {path}")
        if source_ref is not None:
            _assert_local_source_ref(path, source_ref)
        return path

    if not allow_untrusted_remote:
        raise GenesisError(
            "Remote source bodies contain executable code. Inspect the source, "
            "pin it with --ref, and pass --trust-source to authorize inherited "
            "validation."
        )
    if require_remote_ref and not source_ref:
        raise GenesisError(
            "Remote source creation requires --ref to be a full commit SHA."
        )
    if source_ref is not None:
        _validate_source_ref(source_ref)
    if require_remote_ref:
        _validate_remote_creation_ref(source_ref)

    safe_source = _sanitize_repo_url(source_text)
    cache_key = sha256(
        f"{safe_source}\0{source_ref or 'HEAD'}".encode("utf-8")
    ).hexdigest()[:12]
    cache = _cache_root() / "sources" / f"{cache_name}-{cache_key}"
    try:
        if cache.exists():
            shutil.rmtree(cache)
        cache.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise GenesisError(
            f"Could not prepare Genesis source cache at {cache}: {error}. "
            "Set GENESIS_CACHE_DIR to a writable directory."
        ) from error
    result = subprocess.run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            "--filter=blob:none",
            "--no-checkout",
            source_text,
            str(cache),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        shutil.rmtree(cache, ignore_errors=True)
        raise GenesisError(_clone_failure_message(source_text, cache_name, result.stderr, result.stdout))
    try:
        if source_ref is not None:
            fetched = subprocess.run(
                ["git", "fetch", "--depth", "1", "origin", source_ref],
                cwd=cache,
                text=True,
                capture_output=True,
                check=False,
            )
            if fetched.returncode != 0:
                details = fetched.stderr.strip() or fetched.stdout.strip()
                raise GenesisError(
                    f"Could not fetch pinned source ref {source_ref!r}: {details}"
                )
            _git(["checkout", "--detach", "FETCH_HEAD"], cache)
            if require_remote_ref:
                resolved = _git(["rev-parse", "HEAD"], cache)
                if resolved.lower() != source_ref.lower():
                    raise GenesisError(
                        f"Remote source resolved to {resolved}, not requested "
                        f"commit {source_ref}."
                    )
        else:
            _git(["checkout", "--detach", "HEAD"], cache)
        _git(["remote", "set-url", "origin", safe_source], cache)
    except BaseException:
        shutil.rmtree(cache, ignore_errors=True)
        raise
    return cache


def _assert_local_source_ref(path: Path, source_ref: str) -> None:
    _validate_source_ref(source_ref)
    resolved = _git(["rev-parse", f"{source_ref}^{{commit}}"], path)
    head = _git(["rev-parse", "HEAD"], path)
    if resolved != head:
        raise GenesisError(
            f"Local source HEAD {head} does not match requested ref "
            f"{source_ref!r} ({resolved}). Check out that revision first."
        )


def _validate_source_ref(source_ref: str) -> None:
    if (
        len(source_ref) > 200
        or source_ref.startswith("-")
        or not re.fullmatch(r"[A-Za-z0-9._/@{}:+-]+", source_ref)
        or ".." in source_ref
    ):
        raise GenesisError(f"Unsafe source ref: {source_ref!r}")


def _validate_remote_creation_ref(source_ref: str | None) -> None:
    if source_ref is None or FULL_COMMIT_SHA.fullmatch(source_ref) is None:
        raise GenesisError(
            "Remote source creation requires --ref to be a full 40- or "
            "64-character commit SHA; release tags are movable and may only "
            "be used for inspection."
        )


def _clone_failure_message(source: str, cache_name: str, stderr: str, stdout: str) -> str:
    details = (stderr.strip() or stdout.strip() or "Git clone failed.").strip()
    safe_source = _sanitize_repo_url(source)
    details = details.replace(source, safe_source)
    return f"Could not clone source repo {safe_source}: {details}"


def _inspect_source_agent(source_root: Path) -> SourceAgent:
    tracked = _git_tracked_files(source_root)
    body_files = [
        path
        for path in tracked
        if len(path.parts) == 3
        and path.parts[0] == "src"
        and path.name == "body.yaml"
    ]
    contract_files = body_files or [
        path
        for path in tracked
        if len(path.parts) == 3
        and path.parts[0] == "src"
        and path.name == "identity.yaml"
    ]
    if len(contract_files) != 1:
        raise GenesisError(
            "Source repo must contain exactly one tracked body.yaml (or legacy "
            f"identity.yaml) under src/: {source_root}"
        )
    body_file = source_root / contract_files[0]
    try:
        body_text = body_file.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise GenesisError(
            f"Tracked agent body is not UTF-8 text: {contract_files[0].as_posix()}"
        ) from error
    body = body_file.parent
    package = body.name
    return SourceAgent(
        package=package,
        name=_read_body_scalar(body_text, "name") or _display_name(body.name),
        generation=_read_body_int(body_text, "generation", default=0),
        root=source_root,
        body_text=body_text,
        body_path=contract_files[0],
        manifest=_load_body_manifest(source_root, tracked, package),
    )


def _transformed_validation_args(
    source_agent: SourceAgent,
    package: str,
    display_name: str,
) -> tuple[str, ...]:
    validation_args = (
        source_agent.manifest.validation_args
        if source_agent.manifest is not None
        else DEFAULT_VALIDATION_ARGS
    )
    return tuple(
        _transform_text(argument, source_agent, package, display_name)
        for argument in validation_args
    )


def _render_skill_index(
    body_text: str,
    source_package: str,
    package: str,
    source_name: str,
    display_name: str,
) -> str:
    skills = _parse_body_skills(body_text)
    if not skills:
        skills = [
            {"name": "coding", "path": f"src/{source_package}/skills/coding"},
            {"name": "github", "path": f"src/{source_package}/skills/github"},
            {"name": "telegram", "path": f"src/{source_package}/skills/telegram"},
        ]
    rendered: list[str] = []
    for skill in skills:
        name = skill.get("name", "").strip()
        if not name:
            continue
        rendered.append(f"  - name: {_yaml_scalar(name)}")
        for key, value in skill.items():
            if key == "name" or not value:
                continue
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", key):
                raise GenesisError(f"Unsafe identity skill field: {key!r}")
            transformed = (
                value.replace(source_package, package)
                .replace(source_name, display_name)
            )
            rendered.append(f"    {key}: {_yaml_scalar(transformed)}")
    return "\n".join(rendered)


def _parse_body_skills(body_text: str) -> list[dict[str, str]]:
    skills: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    in_skills = False
    for raw_line in body_text.splitlines():
        stripped = raw_line.strip()
        if stripped == "skills:":
            in_skills = True
            continue
        if in_skills and raw_line and not raw_line.startswith((" ", "\t")):
            break
        if not in_skills or not stripped:
            continue
        if stripped.startswith("- "):
            if current:
                skills.append(current)
            current = {}
            item = stripped[2:].strip()
            if ":" in item:
                key, _separator, value = item.partition(":")
                current[key.strip()] = value.strip()
            continue
        if current is not None and ":" in stripped:
            key, _separator, value = stripped.partition(":")
            current[key.strip()] = value.strip()
    if current:
        skills.append(current)
    return skills


def _read_body_scalar(text: str, key: str) -> str | None:
    match = re.search(rf"^{re.escape(key)}:\s*(.+?)\s*$", text, re.MULTILINE)
    return match.group(1).strip() if match else None


def _read_body_int(text: str, key: str, default: int) -> int:
    value = _read_body_scalar(text, key)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as error:
        raise GenesisError(f"Invalid integer identity field {key}: {value}") from error


def _is_remote_source(source: str) -> bool:
    return source.startswith(("https://", "http://", "git@"))


def _display_name(name: str) -> str:
    return _package_name(name).capitalize()


def _package_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "", name.strip().lower())
    if not cleaned or not cleaned[0].isalpha():
        raise GenesisError("Agent name must start with a letter.")
    return cleaned
