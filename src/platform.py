"""
platform.py — chat-based campaign launcher (reference implementation)

Plain-language intent -> validated spec -> Meta API payloads -> launch (paused)
-> monitor loop -> rule-based scale/hold/kill recommendations.

Demo without credentials or spend:

    python src/platform.py --mock
"""
import argparse
import json
import os
import random
import re
import sys
import time
from pathlib import Path

try:
    import anthropic
except ImportError:
    sys.exit("pip install anthropic")

CLAUDE_MODEL = "claude-sonnet-5"

PARSER_SYSTEM = """You convert a media buyer's free-text instruction into a strict
JSON campaign spec for Meta. If the instruction underdetermines the spec, list the
missing fields in "questions" and leave them null. Never invent budgets or geos.
Schema:
{"objective": "CONVERSIONS|TRAFFIC|LEADS|null", "geos": ["DE"], "daily_budget_eur": 0,
 "age_min": 18, "age_max": 65, "ad_set_count": 1, "split_by": "angle|audience|null",
 "start_date": "YYYY-MM-DD|null", "campaign_name": "...", "questions": ["..."]}
Answer with JSON only."""


# ── Stage 1: intent -> spec (LLM at the edge) ────────────────────────────────

def parse_intent(client, text):
    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1000,
        system=[{"type": "text", "text": PARSER_SYSTEM,
                 "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": text}],
    )
    raw = re.sub(r"^```(json)?|```$", "", response.content[0].text.strip(), flags=re.M)
    return json.loads(raw)


# ── Stage 2: validation — hard checks before money can move ──────────────────

ACCOUNT_DAILY_CAP_EUR = 5000.0
POLICY_BLOCKED_GEOS = set()          # populated from account policy in production

def validate(spec):
    problems = []
    if spec.get("questions"):
        problems += [f"missing: {q}" for q in spec["questions"]]
    if not spec.get("daily_budget_eur"):
        problems.append("missing: daily budget")
    elif spec["daily_budget_eur"] > ACCOUNT_DAILY_CAP_EUR:
        problems.append(f"budget €{spec['daily_budget_eur']:.0f}/day exceeds account cap")
    blocked = set(spec.get("geos") or []) & POLICY_BLOCKED_GEOS
    if blocked:
        problems.append(f"policy-blocked geos: {sorted(blocked)}")
    if not spec.get("objective"):
        problems.append("missing: objective")
    return problems


# ── Stage 3: payload builders — deterministic code, never the LLM ────────────

def build_payloads(spec):
    campaign = {
        "name": spec["campaign_name"],
        "objective": f"OUTCOME_{spec['objective']}",
        "status": "PAUSED",             # going live is a human act
        "special_ad_categories": [],
    }
    ad_sets = [{
        "name": f"{spec['campaign_name']} · set {i+1}",
        "daily_budget": int(spec["daily_budget_eur"] * 100 / spec["ad_set_count"]),
        "targeting": {
            "geo_locations": {"countries": spec["geos"]},
            "age_min": spec["age_min"],
            "age_max": spec["age_max"],
        },
        "status": "PAUSED",
        "start_time": spec.get("start_date"),
    } for i in range(spec["ad_set_count"])]
    return campaign, ad_sets


# ── Transport: real Meta client or mock simulator ────────────────────────────

class MockMeta:
    """Simulates launches and plausible delivery so the loop demos with zero risk."""

    def launch(self, campaign, ad_sets):
        campaign_id = f"c_{random.randint(100000, 999999)}"
        print(f"  [mock] created {campaign_id} · {len(ad_sets)} ad sets (PAUSED)")
        return campaign_id

    def insights(self, campaign_id, day, daily_budget):
        pace = random.uniform(0.7, 1.15)
        spend = daily_budget * pace
        cpa = random.uniform(14, 42)
        return {"day": day, "spend": spend, "conversions": max(1, int(spend / cpa)),
                "cpa": cpa, "frequency": 1.0 + day * random.uniform(0.05, 0.2)}


# ── Stage 4: monitor + rule engine — recommendations with evidence ───────────

CPA_TARGET_EUR = 25.0
MIN_CONVERSIONS_FOR_SIGNAL = 5

def evaluate(insight, daily_budget):
    rules = []
    pace = insight["spend"] / daily_budget
    if pace < 0.8:
        rules.append(("HOLD", f"underdelivery: {pace:.0%} of planned spend"))
    if insight["conversions"] >= MIN_CONVERSIONS_FOR_SIGNAL:
        if insight["cpa"] <= CPA_TARGET_EUR * 0.8:
            rules.append(("SCALE +20%", f"CPA €{insight['cpa']:.0f} beats target €{CPA_TARGET_EUR:.0f} with signal"))
        elif insight["cpa"] >= CPA_TARGET_EUR * 1.5:
            rules.append(("KILL", f"CPA €{insight['cpa']:.0f} at 150% of target with signal"))
    if insight["frequency"] > 2.5:
        rules.append(("REFRESH CREATIVE", f"frequency {insight['frequency']:.1f}"))
    return rules or [("KEEP", "within all thresholds")]


# ── Chat loop ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    args = parser.parse_args()

    if Path(".env").exists():
        for line in Path(".env").read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())

    client = anthropic.Anthropic()
    transport = MockMeta() if args.mock else None
    if transport is None:
        sys.exit("live mode requires a Meta client — run with --mock for the demo")

    print("campaign launcher — describe a campaign, or 'quit'\n")
    while True:
        text = input("you > ").strip()
        if text.lower() in ("quit", "exit", ""):
            break

        spec = parse_intent(client, text)
        print(f"sys > spec: {json.dumps({k: v for k, v in spec.items() if k != 'questions'})}")

        problems = validate(spec)
        if problems:
            print("sys > blocked:\n      " + "\n      ".join(problems))
            continue

        campaign, ad_sets = build_payloads(spec)
        if input("sys > validation ✓ — launch? (y/n) ").lower() != "y":
            continue
        campaign_id = transport.launch(campaign, ad_sets)

        daily_budget = spec["daily_budget_eur"] / spec["ad_set_count"]
        print("sys > monitoring (simulated 3 days):")
        for day in range(1, 4):
            insight = transport.insights(campaign_id, day, daily_budget)
            recs = evaluate(insight, daily_budget)
            rec_text = "; ".join(f"{action} — {reason}" for action, reason in recs)
            print(f"      day {day}: spend €{insight['spend']:.0f} · "
                  f"CPA €{insight['cpa']:.0f} · {rec_text}")
        print()


if __name__ == "__main__":
    main()
