# Contributing

Genesis is intentionally small. Changes should strengthen reproducible descent,
body/state boundaries, lineage provenance, validation, or safe local operation.

## Local checks

Run:

```bash
python -m unittest discover -s tests -v
```

The Genesis tests build a public synthetic source body at runtime; they must not
depend on access to any private agent repository. A passing run with skipped
core descent tests is not acceptable.

Changes to the body manifest or transformation logic should also be checked
against a clean, pinned public Enoch source using the integration procedure in
the README.

Do not add credentials, memories, logs, chat identifiers, machine-local paths,
or other private agent-instance state to fixtures, commits, or test output.
