# Public Repository Architecture

Status: implemented architecture.

OurArk separates public reference bodies and creation tooling.

## Repositories

```text
our-ark/enoch
  public reference body
  an identity-bearing agent body with its own repository, runtime, skills, and evolution
  default source for new descendants

our-ark/genesis
  creation tool
  no public agent body inside
  creates local descendants from Enoch or any compatible agent body
```

## Why The Reference Body Has Its Own Repo

An agent's codebase is its body. Keeping Enoch as a normal repository gives the
reference body the same lifecycle as every descendant: branches, tests, runtime
state, evolution, and human review. Genesis can materialize Enoch or another
compatible body, rewrite identity, initialize a new repository, and then step
away.

## Genesis Behavior

Default creation:

```bash
bin/genesis create my-agent \
  --mission "Help me run my local AI-native workflow." \
  --repo ../my-agent
```

Default ancestor:

```text
Enoch
```

Custom ancestor:

```bash
bin/genesis create my-agent \
  --from existing-agent \
  --mission "Help me run my local AI-native workflow." \
  --repo ../my-agent \
  --source ../existing-agent
```

Genesis verifies that the source repo contains the requested ancestor identity,
then increments generation by one. Local development may use a clean adjacent
checkout. Remote creation requires explicit trust and a full commit SHA.
