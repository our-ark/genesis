# Genesis Create / Recycle Design

Status: implemented behavior.

Genesis should be able to create a local descendant agent from any existing agent repo and recycle test agents during development.

## Create

```bash
bin/genesis create my-agent \
  --mission "Help me run my local AI-native workflow." \
  --repo ../my-agent
```

V1 behavior:

- create a standalone local repo
- copy the ancestor's runnable body into the new agent
- rename package, launcher, tests, imports, and user-facing references from the ancestor to the new agent name
- preserve lineage through `ancestor: <source agent name>`
- increment `generation` from the source agent
- write `.genesis-agent` as a safety marker
- initialize Git and create the first commit

The generated agent starts with a canonical launcher:

```bash
bin/myagent
```

## Recycle

```bash
genesis recycle --repo ../my-agent --dry-run
genesis recycle --repo ../my-agent --yes
```

V1 behavior:

- delete only local repos with a `.genesis-agent` marker
- refuse paths without the marker
- never delete GitHub remotes
- require `--yes` for permanent deletion
- support `--dry-run` for evidence review

## Identity

Only mission is provided at birth. Personality should emerge through co-evolution with the human instead of being seeded as a prompt decoration.

Generated identity should include:

```yaml
name: Myagent
ancestor: Enoch
generation: <parent generation + 1>
mission: >
  Help me run my local AI-native workflow.
```

Enoch is the default public reference body, but Genesis does not hard-code it
as the only valid ancestor. Any compatible body can become the starting point
for a later descendant.
