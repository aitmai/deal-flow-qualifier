import os
import json
import anthropic

client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"), max_retries=0)

SYSTEM_PROMPT = """You are a senior venture capital analyst with 15 years of experience across early-stage and growth investments.
You evaluate startups with precision, skepticism, and clarity. You do not hype. You do not over-penalize.
You score objectively based only on the information provided, and you flag what is missing.

You must respond ONLY with a valid JSON object — no preamble, no markdown, no explanation outside the JSON."""

SCORING_PROMPT = """Evaluate this startup submission and return a VC scorecard as JSON.

STARTUP DATA:
Company:           {company}
Stage:             {stage}
Sector:            {sector}
Founded:           {founded}
Team Size:         {team_size}
Monthly Revenue:   {mrr}
Monthly Burn:      {burn}
Cash on Hand:      {cash}
TAM (billions):    ${tam}B
Prior Funding:     {prior_funding}
Notable Investors: {investors}
Website:           {website}
YC Batch:          {yc_batch}

Description:
{summary}

Score each criterion from 1–10. Be honest. A 7 is good. A 9 is exceptional. A 3 means real concerns.
Each criterion has a weight — the weighted score is (raw score × weight). Total is out of 100.

CRITERIA & WEIGHTS:
1. market_size        (weight 20) — TAM size, growth rate, and market timing
2. team               (weight 20) — Founder background, relevant experience, domain expertise
3. traction           (weight 20) — Revenue, users, growth rate, retention signals
4. moat               (weight 15) — Defensibility: IP, network effects, switching costs, data advantage
5. business_model     (weight 15) — Revenue model clarity, unit economics, path to profitability
6. capital_efficiency (weight  5) — How well they deploy capital; burn vs. revenue ratio
7. risk               (weight  5) — Overall risk level (10 = lowest risk, 1 = highest risk)

WEIGHTED SCORE FORMULA:
(market_size × 2) + (team × 2) + (traction × 2) + (moat × 1.5) + (business_model × 1.5) + (capital_efficiency × 0.5) + (risk × 0.5)
Max possible = 100.

VERDICT RULES:
- Score >= 80: PASS
- Score 60-79: WATCH
- Score < 60: NO

Respond ONLY with this exact JSON structure:
{{
  "scores": {{
    "market_size": <1-10>,
    "team": <1-10>,
    "traction": <1-10>,
    "moat": <1-10>,
    "business_model": <1-10>,
    "capital_efficiency": <1-10>,
    "risk": <1-10>
  }},
  "total_score": <weighted total out of 100, rounded to 1 decimal>,
  "verdict": "<PASS|WATCH|NO>",
  "strengths": "<2-3 sentence summary of strongest signals>",
  "concerns": "<2-3 sentence summary of biggest red flags or missing info>",
  "next_step": "<one specific recommended action>"
}}"""


WEIGHTS = {
    "market_size": 2.0,
    "team": 2.0,
    "traction": 2.0,
    "moat": 1.5,
    "business_model": 1.5,
    "capital_efficiency": 0.5,
    "risk": 0.5,
}


def _decode(response):
    raw = getattr(response.content[0], "text", "") if response.content else ""
    try:
        if not isinstance(raw, str):
            raise ValueError("Model response must contain JSON text")
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("Model response must be a JSON object")
        return raw, parsed, []
    except ValueError as exc:
        return raw if isinstance(raw, str) else "", {}, [str(exc)]


def _validated_scores(parsed):
    scores = parsed.get("scores")
    if not isinstance(scores, dict):
        return {}, ["Model response must contain a scores object"]
    valid, issues = {}, []
    for criterion in WEIGHTS:
        value = scores.get(criterion)
        # bool is a subclass of int; the range check also rejects NaN/Infinity.
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 1 <= value <= 10
        ):
            issues.append(f"{criterion}: expected a number from 1 to 10")
        else:
            valid[criterion] = value
    return valid, issues


def _result(deal, analysis, scores, issues=(), verdict=None):
    total = None
    if verdict is None:
        if len(scores) == len(WEIGHTS):
            total = round(sum(scores[k] * w for k, w in WEIGHTS.items()), 1)
            verdict = "PASS" if total >= 80 else "WATCH" if total >= 60 else "NO"
        else:
            verdict = "NEEDS_REVIEW"
    result = {
        "company": deal["company"], "sector": deal.get("sector", ""),
        "stage": deal.get("stage", ""), "scores": scores,
        "total_score": total, "verdict": verdict,
    }
    for key in ("strengths", "concerns", "next_step"):
        value = analysis.get(key, "")
        result[key] = value if isinstance(value, str) else ""
    if issues:
        result["review_reason"] = f"{len(scores)} of 7 criteria scored. " + "; ".join(issues)
        result["next_step"] = "Review the unresolved criteria before assigning a final verdict."
    return result


def qualify_deal(deal, log_fn=None):
    prompt = SCORING_PROMPT.format(
        company=      deal.get("company",      "Unknown"),
        stage=        deal.get("stage",        "Not specified"),
        sector=       deal.get("sector",       "Not specified"),
        founded=      deal.get("founded",      "Not specified"),
        team_size=    deal.get("team_size",    "Not specified"),
        mrr=          deal.get("mrr",          "Not specified"),
        burn=         deal.get("burn",         "Not specified"),
        cash=         deal.get("cash",         "Not specified"),
        tam=          deal.get("tam",          "Not specified"),
        prior_funding=deal.get("prior_funding","Not specified"),
        investors=    deal.get("investors",    "Not specified"),
        website=      deal.get("website",      "Not provided"),
        yc_batch=     deal.get("yc_batch",     "N/A"),
        summary=      deal.get("summary",      "No description provided."),
    )

    messages = [{"role": "user", "content": prompt}]

    def request_scorecard(conversation):
        return client.messages.create(
            model="claude-sonnet-4-6", max_tokens=1000,
            system=SYSTEM_PROMPT, messages=conversation,
        )

    try:
        response = request_scorecard(messages)
    except Exception as exc:
        if log_fn:
            log_fn(f"ERROR qualifying {deal['company']}: {exc}")
        return _result(deal, {
            "concerns": str(exc),
            "next_step": "Try again when the scoring service is available.",
        }, {}, verdict="ERROR")

    raw, analysis, parse_issues = _decode(response)
    scores, issues = _validated_scores(analysis)
    issues = parse_issues + issues
    if issues:
        unresolved = [key for key in WEIGHTS if key not in scores]
        if log_fn:
            log_fn(f"Retrying {deal['company']} once: " + "; ".join(issues))
        repair_prompt = (
            "Repair the invalid scorecard using the original startup data. "
            "Return a JSON object with a scores object for these criteria only: "
            + ", ".join(unresolved) + ". Each must be a number from 1 to 10. "
            "Do not invent facts. The following scores are already valid and will "
            "be preserved unchanged: " + json.dumps(scores) + ". Validation issues: "
            + "; ".join(issues)
        )
        try:
            repaired = request_scorecard(messages + [
                {"role": "assistant", "content": raw or "No text response."},
                {"role": "user", "content": repair_prompt},
            ])
            _, repair_analysis, repair_parse_issues = _decode(repaired)
            repaired_scores, _ = _validated_scores(repair_analysis)
            # Only fill gaps. A repair must never change an already valid score.
            scores.update({k: v for k, v in repaired_scores.items() if k in unresolved})
            for key in ("strengths", "concerns", "next_step"):
                if not isinstance(analysis.get(key), str) or not analysis[key]:
                    analysis[key] = repair_analysis.get(key, "")
            _, issues = _validated_scores({"scores": scores})
            issues = repair_parse_issues + issues
        except Exception as exc:
            issues.append(f"Repair attempt failed: {exc}")

    result = _result(deal, analysis, scores, issues)
    if log_fn:
        summary = result.get("review_reason", f"score: {result['total_score']}/100")
        log_fn(f"  → {deal['company']}: {result['verdict']} ({summary})")
    return result
