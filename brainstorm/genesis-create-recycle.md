# Genesis Create / Recycle Design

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

The generated agent should start with:

```bash
bin/my_agent
```

## Recycle

```bash
bin/genesis recycle --repo ../my-agent
```

V1 behavior:

- delete only local repos with a `.genesis-agent` marker
- refuse paths without the marker
- never delete GitHub remotes
- require no extra confirmation flag so repeated tests stay easy

## Identity

Only mission is provided at birth. Personality should emerge through co-evolution with the human instead of being seeded as a prompt decoration.

Generated identity should include:

```yaml
name: Adam
ancestor: Adam
generation: 1
mission: >
  Help me run my local AI-native workflow.
```

Adam is the default source when no `--from` or `--source` is provided, but Genesis should not hard-code Adam as the only valid ancestor. A stronger descendant can become the starting point for a later descendant.
