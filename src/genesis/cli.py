from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from genesis.creator import (
    DEFAULT_ANCESTOR,
    GenesisError,
    SourceInspection,
    create_agent,
    inspect_source,
    recycle_agent,
)
from genesis.extension import (
    STABLE_ENOCH_COMMIT,
    create_extension_package,
)


def main() -> None:
    parser = argparse.ArgumentParser(prog="genesis")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create", help="Create a local descendant agent.")
    create.add_argument("name")
    create.add_argument("--from", dest="ancestor", default=DEFAULT_ANCESTOR)
    create.add_argument("--mission", required=True)
    create.add_argument("--repo", required=True)
    create.add_argument("--source", help="Local path or Git URL for the ancestor agent repo.")
    create.add_argument(
        "--ref",
        dest="source_ref",
        help="Full source commit SHA; required for remote creation.",
    )
    create.add_argument(
        "--trust-source",
        action="store_true",
        help="Authorize execution of validation inherited from a remote source body.",
    )
    create.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect the source and creation plan without writing the target repo.",
    )

    inspect = subparsers.add_parser(
        "inspect-source",
        help="Inspect a source body without executing inherited validation.",
    )
    inspect.add_argument("--from", dest="ancestor", default=DEFAULT_ANCESTOR)
    inspect.add_argument("--source", help="Local path or Git URL for the ancestor agent repo.")
    inspect.add_argument("--ref", dest="source_ref", help="Source commit or release tag.")

    extend = subparsers.add_parser(
        "extend",
        help="Create an independently packaged Enoch AgentExtension.",
    )
    extend.add_argument("name")
    extend.add_argument("--repo", required=True)
    extend.add_argument(
        "--description",
        required=True,
        help="One-line command summary for /help.",
    )
    extend.add_argument(
        "--command",
        dest="extension_command",
        help="Chat command name; defaults to the normalized extension name.",
    )
    extend.add_argument(
        "--help-heading",
        help="One-line /help section heading.",
    )
    extend.add_argument(
        "--enoch-ref",
        default=STABLE_ENOCH_COMMIT,
        help="Full Enoch host commit SHA; defaults to the v0.4.0 release.",
    )
    extend.add_argument(
        "--dry-run",
        action="store_true",
        help="Display the extension package plan without writing it.",
    )

    recycle = subparsers.add_parser("recycle", help="Recycle a local Genesis-created agent repo.")
    recycle.add_argument("--repo", required=True)
    recycle.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and display the repo that would be deleted.",
    )
    recycle.add_argument(
        "--yes",
        action="store_true",
        help="Confirm permanent deletion after validation.",
    )

    args = parser.parse_args()
    try:
        if args.command == "create":
            if args.dry_run:
                inspection = inspect_source(
                    ancestor=args.ancestor,
                    source=args.source,
                    source_ref=args.source_ref,
                )
                _print_source_inspection(inspection)
                print(f"Target: {Path(args.repo).expanduser().resolve()}")
                print(f"Descendant: {args.name}")
                print("Dry run only; no target files were written.")
                return
            result = create_agent(
                name=args.name,
                ancestor=args.ancestor,
                mission=args.mission,
                repo=Path(args.repo),
                source=args.source,
                source_ref=args.source_ref,
                trust_source=args.trust_source,
            )
            print(f"Created {result.name} from {result.ancestor}.")
            print(f"Repo: {result.repo}")
            print(f"Launcher: {result.launcher}")
            print(f"Parent at birth: {result.parent_commit_sha}")
            print(f"Birth commit: {result.birth_commit_sha}")
            print(f"Current commit: {result.commit_sha}")
        elif args.command == "inspect-source":
            inspection = inspect_source(
                ancestor=args.ancestor,
                source=args.source,
                source_ref=args.source_ref,
            )
            _print_source_inspection(inspection)
        elif args.command == "extend":
            result = create_extension_package(
                args.name,
                repo=Path(args.repo),
                description=args.description,
                command=args.extension_command,
                help_heading=args.help_heading,
                enoch_ref=args.enoch_ref,
                dry_run=args.dry_run,
            )
            action = "Would create" if result.dry_run else "Created"
            print(f"{action} agent extension {result.name}.")
            print(f"Repo: {result.repo}")
            print(f"Package: {result.package}")
            print(f"Command: /{result.command}")
            print(f"Agent Extension API: {result.api_version}")
            print(
                f"Enoch: {result.enoch_version} "
                f"({result.enoch_commit})"
            )
            print(f"Files ({len(result.files)}):")
            for path in result.files:
                print(f"- {path.as_posix()}")
            if result.dry_run:
                print("Dry run only; no extension files were written.")
        elif args.command == "recycle":
            if args.dry_run and args.yes:
                raise GenesisError("Choose either --dry-run or --yes, not both.")
            result = recycle_agent(
                Path(args.repo),
                confirmed=args.yes,
                dry_run=args.dry_run,
            )
            action = "Would recycle" if not result.deleted else "Recycled"
            print(f"{action} {result.name}: {result.repo}")
    except GenesisError as error:
        print(error)
        sys.exit(1)


def _print_source_inspection(inspection: SourceInspection) -> None:
    schema = (
        str(inspection.manifest_schema)
        if inspection.manifest_schema is not None
        else "legacy conventions"
    )
    command = "python " + " ".join(inspection.validation_args)
    print(f"Source: {inspection.name} ({inspection.package})")
    print(f"Generation: {inspection.generation}")
    print(f"Commit: {inspection.commit_sha}")
    print(f"Materialized checkout: {inspection.root}")
    print(f"Body manifest: {schema}")
    print(f"Tracked body files ({len(inspection.body_files)}):")
    for body_file in inspection.body_files:
        print(f"- {body_file}")
    print(f"Inherited validation: {command}")
    if inspection.runtime_dependencies:
        print(f"Runtime dependencies ({len(inspection.runtime_dependencies)}):")
        for dependency in inspection.runtime_dependencies:
            requirement = re.sub(
                r"(https?://)[^/@\s]+@",
                r"\1",
                dependency.requirement,
            )
            print(
                f"- {dependency.name}: {requirement} "
                f"(import: {dependency.import_name})"
            )
            if dependency.local_source is not None:
                print(f"  local source: {dependency.local_source}")
    else:
        print("Runtime dependencies: none")


if __name__ == "__main__":
    main()
