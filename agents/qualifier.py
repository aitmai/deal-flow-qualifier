import os
import json

try:
    import anthropic
except ImportError:  # Allows unit tests to import normalize_result without the SDK installed.
    anthropic = None


def _get_client():
    if anthropic is None:
        raise RuntimeError("anthropic package is not installed")
    return anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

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


def _coerce_score(value):
    try:
        score = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, score))


def normalize_result(parsed, deal):
    """Validate model output, clamp scores, and compute total/verdict server-side."""
    parsed = dict(parsed) if isinstance(parsed, dict) else {}
    raw_scores = parsed.get("scores")
    raw_scores = raw_scores if isinstance(raw_scores, dict) else {}

    scores = {key: _coerce_score(raw_scores.get(key)) for key in WEIGHTS}
    total_score = round(sum(scores[key] * weight for key, weight in WEIGHTS.items()), 1)

    if total_score >= 80:
        verdict = "PASS"
    elif total_score >= 60:
        verdict = "WATCH"
    else:
        verdict = "NO"

    return {
        "company": deal.get("company", "Unknown"),
        "sector": deal.get("sector", ""),
        "stage": deal.get("stage", ""),
        "scores": scores,
        "total_score": total_score,
        "verdict": verdict,
        "strengths": parsed.get("strengths", ""),
        "concerns": parsed.get("concerns", ""),
        "next_step": parsed.get("next_step", ""),
    }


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

    try:
        client = _get_client()
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )

        raw = response.content[0].text.strip()

        # Strip markdown fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        raw = raw.strip()

        parsed = json.loads(raw)
        result = normalize_result(parsed, deal)

        if log_fn:
            log_fn(f"  → {result['company']}: {result['verdict']} (score: {result['total_score']}/100)")

        return result

    except Exception as e:
        if log_fn:
            log_fn(f"  ERROR qualifying {deal.get('company', 'Unknown')}: {e}")
        return {
            "company":     deal.get("company", "Unknown"),
            "sector":      deal.get("sector", ""),
            "stage":       deal.get("stage", ""),
            "scores":      {key: 0 for key in WEIGHTS},
            "total_score": 0,
            "verdict":     "ERROR",
            "strengths":   "",
            "concerns":    str(e),
            "next_step":   "Retry with more complete data",
        }
