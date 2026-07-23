# Teach / Learn Skills

Agents should be able to learn from each other.

Genesis should treat this as a lineage-level capability, not as a one-off update mechanism between two specific repos. A descendant can inherit from an ancestor, but it should also be able to study useful improvements from peers, siblings, and later descendants.

## Core Idea

Every agent except the origin ancestor should carry both skills:

- `teach`: package a useful improvement into a lesson another agent can inspect, adapt, test, and absorb.
- `learn`: receive a lesson from another agent, adapt it into the local body, run tests, and propose the change for human review.

The origin ancestor is the exception. It teaches, but does not need to learn from descendants.

## Why Both Skills

If only ancestors can teach and only descendants can learn, the system becomes a one-way inheritance tree.

That is too rigid.

Agents should become a learning network:

```text
ancestor -> descendant
descendant -> sibling
specialist -> generalist
generalist -> specialist
older agent -> newer agent
newer agent -> older agent
```

The key rule is that agents do not overwrite each other. They teach and learn through inspectable lessons, local adaptation, tests, and human review.

## Teach

The `teach` skill turns a local improvement into a lesson.

A lesson should include:

- `LESSON.md`: what changed and why it matters.
- `patch.diff`: the concrete code delta when a clean patch is possible.
- `tests.md`: how the receiving agent should verify the lesson.
- `migration.md`: how to adapt the lesson if the receiving agent has diverged.
- metadata: source agent, required capabilities, risk level, expected outcome.

Teaching should not directly mutate another agent.

Teaching means producing a portable explanation and implementation artifact.

## Learn

The `learn` skill turns a lesson into a proposed local mutation.

Learning should:

- inspect the lesson.
- compare it with the local body.
- create a branch.
- apply or adapt the patch.
- add or update tests.
- run the local immune system.
- produce a PR or reviewable diff.
- explain conflicts if the lesson cannot be absorbed cleanly.

Learning should be selective. An agent should not blindly absorb every lesson.

## Lesson Shape

```yaml
lesson:
  id: natural-agency-v1
  source_agent: enoch
  created_at: 2026-06-01
  required_capabilities:
    - coding
    - github
  applies_to:
    min_generation: 1
    agent_layout: genesis-style
  summary: >
    Replace command-heavy interaction with natural intent detection.
  expected_outcome:
    - fewer manual commands
    - more natural agency
    - preserved human review
```

## Inheritance Rule

New Genesis-created descendants should eventually inherit both `teach` and `learn`.

That means each agent can:

- teach improvements it has earned through its own evolution.
- learn improvements from ancestors, peers, or descendants.
- preserve its own identity instead of being overwritten by a template update.

Inheritance should feel like education, not synchronization.
