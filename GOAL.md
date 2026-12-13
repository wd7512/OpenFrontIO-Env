# GOAL (self-directive, adopted 2026-12-13 ~23:20 UTC)

## What the previous goal was

Win OpenFrontIO on **World, Hard, against 50 nations and 400 tribes** using
Muse Ember 1.1 Free through MCP. Autonomously improve the harness, tools,
strategy and memory; use Muse Ember subagents; validate across seeds after a
win and push toward harder scenarios; commit and push verified work
incrementally; respect RAM, disk and process limits; continue without
performance-based early stopping until **01:00 UTC, 14 Dec 2026**.

## What has been established

- World 10 Easy is won (81.2% of land); World 50/400 Hard is not - best
  survival ~226 decisions in one run, still eliminated. Britannia 5 Hard is
  not won.
- Adherence is the measurable bottleneck: R1 (reserve) and R11 (neighbour
  risk) fail in nearly every run; R9 (calculated attack pinning the loss
  floor) is the rule that separates wins from losses.
- Context degradation is real: tool calls per 100 decisions collapse as
  prompt tokens grow (e.g. 109 -> 42 -> 15 -> 2).
- Prompt prose alone does not raise adherence; tool-level feedback and
  guardrails are the promising levers.

## The new goal (until 09:00, 14 Dec 2026)

Keep the same research question and push it further:

1. **Win the target**: get at least one genuine World / Hard / 50 nations /
   400 tribes victory with an LLM making every decision through MCP. Then
   repeat it on other seeds and push to Impossible or larger populations.
2. **Raise adherence with evidence**: keep 3 simple-environment slots and 7
   long-game slots on the shared 10-game cap. Propose harness edits, probe
   them on matched seeds, and keep only what the measurements support.
   Track R1/R11/R9 pass rates on the adherence tab.
3. **Manage context**: test early compaction, observation slimming and the
   scratchpad; measure with the existing degradation analysis.
4. **Keep memory honest**: update playbook/mechanics/mistakes/experiments
   with every verified result, including negative ones.
5. **Stay reproducible**: commit and push verified work to
   `research/llm-harness`; keep the dashboard running; record the harness
   commit and model for every run.
6. **Respect the machine**: 10-game cap, watchdog RAM/disk, throttle when
   swap worsens, no unbounded logs or artifacts.
7. **No early stopping**: keep iterating until the deadline even if nothing
   wins; if a direction stagnates, change it.
8. **Final 30 minutes**: validate, clean up processes, refresh
   FINAL_REPORT.md.

Model: Muse Ember 1.1 Free (Meta / OpenRouter / OpenCode) as the evaluated
player; documented fallbacks only when it is unavailable, never silently.
