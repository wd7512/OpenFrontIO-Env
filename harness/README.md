# Harness² preparation

This directory maps our OpenFrontIO player harness onto the eight editable
components of Google Research's Harness² (arXiv 2610.14224) so harness
changes can be proposed, probed on matched games, and composed from evidence
rather than vibes.

| Harness² component | Our file(s) |
|---|---|
| system prompt | `components/system-prompt.md` |
| guardrails | `components/guardrails.md` |
| memory | `../memory/` (playbook, rules, mechanics, mistakes, experiments, progress) |
| tool guidance | `components/tool-guidance.md` |
| subagents | `components/subagents.md` |
| skills | `../.opencode/skills/`, `components/skills.md` |
| scripts | `../scripts/` (launch_player, check_rules, run_pool, serve_dashboard) |
| plugins | `../.opencode/plugins-available/`, `components/plugins.md` |

## The loop

1. **Propose** two candidate edits to one component (invariant: fixes a
   recurring deficiency; domain-specific: targets OpenFrontIO).
2. **Probe** each candidate on matched games: same map/difficulty/opponents/
   seed, different harness only. Score with `scripts/check_rules.py` plus the
   outcome.
3. **Compose** the next harness from what the probe evidence supports, and
   record it in `EXPERIENCE.md`.

A probe is a batch, e.g.:

```bash
# variant A (current harness)
uv run python scripts/launch_player.py --name probe-a-1 --map world ... \
  --memory memory/rules.md --memory memory/mechanics.md
# variant B (candidate edit)
uv run python scripts/launch_player.py --name probe-b-1 --map world ... \
  --memory memory/rules.md --memory memory/mechanics.md --memory harness/candidates/safe-percent.md
uv run python scripts/check_rules.py --run runs/probe-a-1 --run runs/probe-b-1
```

Keep probes matched on the world seed (`--game-id`) and scenario, and keep the
model fixed per comparison.
