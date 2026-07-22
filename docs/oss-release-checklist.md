# OSS Release Checklist

Genesis is ready to announce only when every required item below is complete.

## Artifact boundary

- [x] Choose and add an OSI-approved `LICENSE`.
- [ ] Publish Genesis from a clean-root history that contains no private
      lineage body, private state, credentials, or machine-local artifacts.
- [ ] Remove obsolete remote branches that expose private lineage bodies after
      the clean public repository is established.
- [ ] Audit the complete public history, not only the current tree, with a
      credential scanner and a manual search for memories, logs, chat
      identifiers, tokens, and machine-local paths.
- [x] Confirm that Enoch's `genesis.toml` includes only body files and excludes
      `.enoch/`, credentials, memories, logs, and instance metadata.

## Reproducibility gates

- [ ] Run Genesis tests on Python 3.11, 3.12, and 3.13 with no skipped core
      descent tests:

      ```bash
      python -m unittest discover -s tests -v
      ```

- [ ] Run the complete Enoch suite from a clean source commit:

      ```bash
      python -m unittest discover -s tests -q
      ```

- [ ] From Genesis, run the cross-artifact release gate against that exact
      Enoch commit:

      ```bash
      python scripts/verify_enoch_descent.py \
        --source ../enoch \
        --ref HEAD \
        --name my-agent
      ```

- [ ] Inspect the generated descendant and confirm that no private source state
      crossed the manifest boundary.

## Release identifiers

- [ ] Tag immutable Genesis and Enoch release commits.
- [ ] Replace README placeholder refs with the public Enoch release tag or full
      commit.
- [ ] Update the paper's reproducibility snapshot with the final public commits,
      Python version, focused test counts, commands, and artifact URLs.
- [ ] Publish release notes that identify the manifest schema version and any
      compatibility break.
