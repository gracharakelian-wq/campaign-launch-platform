# Campaign Launch Platform

A chat-based interface for launching and managing paid social campaigns: a media buyer
describes the campaign in plain language, the system parses it into a validated spec,
builds the Meta Marketing API payloads, launches, then monitors delivery and applies
rule-based scale/kill recommendations. Campaign setup and babysitting become a
conversation.

> **Reference implementation.** I built and ran the production version against live ad
> accounts; that code is proprietary to the team it was built for. This repo is a clean
> rebuild of the same architecture. It ships with a **mock mode** so the full flow runs
> end to end without credentials or spend.

## The idea

Media buyers lose hours to two things: clicking through campaign setup, and staring at
dashboards deciding what to touch. Both are systematizable.

```
you > launch a conversions campaign for the sleep supplement, DE + AT,
      €400/day, broad 30-55, 3 ad sets by angle, start tomorrow

sys > parsed spec: [conversions | DE,AT | €400/day | 3 ad sets | start 2026-07-23]
      validation: ✓ budget within account cap  ✓ geo policy ok  ✓ pixel active
      launch? (y/n)

you > y

sys > created campaign c_120210 · 3 ad sets · 9 ads (paused for review)
```

Then the monitor takes over: delivery checks, spend pacing, CPA drift against target —
surfaced as recommendations with reasons, so the buyer stays in command and the system
does the watching.

## Architecture

```mermaid
flowchart LR
    A[Chat input<br/>plain language] --> B[Claude:<br/>intent -> campaign spec]
    B --> C[Validation layer<br/>budget caps, geo policy,<br/>tracking prerequisites]
    C --> D[Payload builders<br/>campaign / ad set / ad]
    D --> E[Meta Marketing API<br/>or mock transport]
    E --> F[Monitor loop<br/>delivery, pacing, CPA drift]
    F --> G[Rule engine<br/>scale / hold / kill<br/>recommendations]
    G --> A
```

- **Intent parsing** — Claude converts free-text into a strict JSON campaign spec
  (objective, geos, budget, schedule, audience, structure), with clarifying questions
  when the input underdetermines the spec.
- **Validation before money moves** — hard checks (budget caps, geo/policy flags,
  pixel/CAPI presence) run before any API call; every launch requires an explicit
  confirmation step.
- **Payload builders** — deterministic code, never the LLM, constructs the actual API
  payloads. The LLM decides *what*; typed builders decide *how*. That boundary is the
  safety model.
- **Monitor + rule engine** — scheduled checks read insights and evaluate rules
  (spend pacing vs plan, CPA vs target with minimum-signal thresholds, frequency
  ceilings) and emit recommendations with the triggering numbers attached.
- **Mock transport** — `--mock` swaps the Meta client for a simulator with plausible
  delivery curves, so the whole loop is demonstrable in one terminal with zero risk.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env               # ANTHROPIC_API_KEY; Meta creds only for live mode
python src/platform.py --mock      # full flow, no credentials, no spend
```

## Design choices

- **LLM at the edges, determinism in the middle**: language in, language out — but specs,
  payloads, and money-touching logic are typed, validated, and testable code.
- **Paused-by-default launches**: everything is created in `PAUSED` state; going live is
  a human act.
- **Recommendations over automation**: the rule engine proposes with evidence; one-keystroke
  approval applies. Autonomy is earned per-rule, never assumed.
- **Everything is a spec**: campaign intents serialize to JSON, so launches are
  reproducible, diffable, and auditable after the fact.

## Stack

Python · Claude API (intent parsing) · Meta Marketing API · built and iterated with
Claude Code.

## Author

Grach Arakelian — performance marketing lead who builds the systems he runs.
[linkedin.com/in/grach-arakelian-057320233](https://linkedin.com/in/grach-arakelian-057320233) ·
[ad-reporting-pipeline](https://github.com/gracharakelian-wq/ad-reporting-pipeline) ·
[creative-production-pipeline](https://github.com/gracharakelian-wq/creative-production-pipeline)
