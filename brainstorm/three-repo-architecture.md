# Public Repository Architecture

Our-Ark separates public ancestry and creation tooling.

## Repositories

```text
our-ark/adam
  public first functional ancestor
  a real agent body with its own repo, issues, PRs, daemon, memory, and evolution
  default source for new descendants

our-ark/genesis
  creation tool
  no public agent body inside
  creates new local descendants from Adam or any existing agent repo
```

## Why Adam Has His Own Repo

Adam should be a real agent, not a vendored template inside Genesis.

An agent's codebase is its body. If Adam lives as a normal repo, he has the same lifecycle as every descendant: branches, tests, GitHub history, daemon runtime, memory, and human review.

Genesis can clone Adam or another existing agent, rewrite identity, initialize a new repo, and then step away.

## Genesis Behavior

Default creation:

```bash
bin/genesis create my-agent \
  --mission "Help me run my local AI-native workflow." \
  --repo ../my-agent
```

Default ancestor:

```text
Adam
```

Custom ancestor:

```bash
bin/genesis create my-agent \
  --from existing-agent \
  --mission "Help me run my local AI-native workflow." \
  --repo ../my-agent \
  --source ../existing-agent
```

Genesis verifies that the source repo contains the requested ancestor identity, then increments generation by one.
