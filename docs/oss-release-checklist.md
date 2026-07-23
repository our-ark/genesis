# OSS Release Checklist

Genesis is ready to announce only when every required item below is complete.

## Artifact boundary

- [x] Choose and add an OSI-approved `LICENSE`.
- [x] Publish Genesis from a clean-root history that contains no private
      lineage body, private state, credentials, or machine-local artifacts.
- [x] Remove obsolete remote branches that expose private lineage bodies after
      the clean public repository is established.
- [x] Audit the complete public history, not only the current tree, with a
      credential scanner and a manual search for memories, logs, chat
      identifiers, tokens, and machine-local paths.
- [x] Confirm that Enoch's `genesis.toml` includes only body files and excludes
      `.enoch/`, credentials, memories, logs, and instance metadata.

## Reproducibility gates

- [x] Run Genesis tests on Python 3.11, 3.12, and 3.13 with no skipped core
      descent tests:

      ```bash
      python -m unittest discover -s tests -v
      ```

- [x] Install the built package normally and verify that the installed CLI can
      inspect a clean source, create a descendant, run inherited validation,
      and pass the descendant tests:

      ```bash
      python -m pip install .
      python scripts/verify_installed_create.py
      ```

- [x] Run the complete Enoch suite from a clean source commit:

      ```bash
      python -m unittest discover -s tests -q
      ```

- [x] From Genesis, run the cross-artifact release gate against that exact
      Enoch commit:

      ```bash
      python scripts/verify_enoch_descent.py \
        --source ../enoch \
        --ref HEAD \
        --name my-agent
      ```

- [x] Inspect the generated descendant and confirm that no private source state
      crossed the manifest boundary.

## Release identifiers

- [x] Tag immutable Genesis and Enoch release commits.
- [x] Replace remote creation refs with the reviewed full Enoch commit SHA.
- [x] Update the paper's reproducibility snapshot with the final public commits,
      Python version, focused test counts, commands, and artifact URLs.
- [x] Publish release notes that identify the manifest schema version and any
      compatibility break.

## v0.1.0 verification record

- Genesis public history begins at a clean root and exposes only `main` and the
  `v0.1.0` release tag.
- Enoch v0.1.0 source commit:
  `a4666d9955436a6e93d9f0ccd58ec6256ff20b68`.
- Genesis: 28 tests passed locally on Python 3.12; GitHub Actions passed on
  Python 3.11, 3.12, and 3.13, plus macOS/Python 3.12.
- Enoch: 519 tests passed from an anonymous v0.1.0 clone on Python 3.12;
  GitHub Actions passed on Python 3.11, 3.12, and 3.13.
- The Genesis × Enoch gate created and validated a fresh descendant from the
  public Enoch v0.1.0 tag without copying private state or shared-library
  source.
- Gitleaks 8.30.1 reported no leaks in either final public history.
