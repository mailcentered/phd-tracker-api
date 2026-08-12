"""
Selection probability model.

Design principle: start from the empirical base rate for funded PhD positions
and adjust multiplicatively on evidence, rather than starting at 100% and
subtracting. Odds-space multiplication keeps the result in [0,1] naturally and
makes each factor's contribution auditable.

    odds = base_odds(competition)
    odds *= profile_fit_multiplier
    odds *= supervisor_multiplier
    p    = odds / (1 + odds)

Honesty constraints baked in:
  * Per-supervisor admission rates are not public data anywhere. We never claim
    one. We model *receptivity* from evidence the applicant can actually gather
    and degrade to neutral (1.0x) when that evidence is absent.
  * Every score carries a confidence band. Thin evidence produces a wide band.
    A point estimate with no band would imply precision we do not have.
"""

from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------------------
# Competition
# ---------------------------------------------------------------------------

# Applicants per funded position. Anchored on reported ranges for funded STEM
# doctoral positions: elite departments routinely see 100+ applicants per
# funded slot, mid-tier institutions in niche subfields see 10-30.
UNI_TIER_APPLICANTS = {
    "elite": 110,      # top ~50 global, e.g. Oxford, MIT, ETH
    "strong": 55,      # top ~200, e.g. Glasgow, Twente, KTH
    "mid": 28,         # ranked but not prominent
    "regional": 14,    # local or teaching-led institutions
}

FUNDING_MULTIPLIER = {
    "fully_funded": 1.0,    # baseline: these are what everyone chases
    "partial": 0.55,        # fewer applicants tolerate a funding gap
    "unfunded": 0.25,
}

# Hot subfields draw disproportionate applications.
FIELD_HEAT = {
    "very_high": 1.6,   # LLMs, agentic AI, generative models
    "high": 1.3,        # general ML, computer vision
    "moderate": 1.0,    # applied sensing, XAI, health informatics
    "niche": 0.7,       # narrow interdisciplinary topics
}


@dataclass
class CompetitionInputs:
    uni_tier: str = "strong"
    funding_type: str = "fully_funded"
    field_heat: str = "moderate"
    aggregator_count: int = 1      # how many boards carried the ad
    days_since_posted: int = 7
    explicit_applicant_count: Optional[int] = None  # if the ad states it


def estimate_applicants(c: CompetitionInputs) -> float:
    """Estimated size of the applicant pool competing for this position."""
    if c.explicit_applicant_count:
        return float(c.explicit_applicant_count)

    base = UNI_TIER_APPLICANTS.get(c.uni_tier, 40)
    base *= FUNDING_MULTIPLIER.get(c.funding_type, 1.0)
    base *= FIELD_HEAT.get(c.field_heat, 1.0)

    # Visibility: an ad syndicated across five boards reaches far more people
    # than one buried on a departmental page. Sub-linear, so it does not explode.
    base *= 1.0 + 0.18 * max(0, c.aggregator_count - 1)

    # Exposure time. Most applications arrive in the first fortnight; after that
    # the pool grows slowly. Applying early is a real, if modest, edge.
    if c.days_since_posted <= 3:
        base *= 0.62
    elif c.days_since_posted <= 7:
        base *= 0.78
    elif c.days_since_posted <= 14:
        base *= 0.92

    return max(3.0, base)


def base_odds_from_competition(applicants: float) -> float:
    """Odds for an average applicant in a pool of this size.

    Not simply 1/N: most positions shortlist several candidates, and a large
    share of any applicant pool is unqualified or ineligible. Empirically
    roughly a third of applications are non-serious, and ~3 candidates reach
    serious consideration.
    """
    effective_pool = max(2.0, applicants * 0.66)
    shortlist_slots = 3.0
    p = min(0.45, shortlist_slots / effective_pool) * 0.55  # shortlist -> offer
    return p / (1 - p)


# ---------------------------------------------------------------------------
# Profile fit
# ---------------------------------------------------------------------------


@dataclass
class ProfileInputs:
    topic_similarity: float = 0.5     # 0-1, embedding cosine against interests
    method_overlap: float = 0.5       # 0-1, shared techniques/tooling
    has_publications: bool = False
    degree_match: bool = True         # MSc in a directly relevant field
    meets_hard_requirements: bool = True   # GRE, IELTS, medical bg, etc.
    eligible: bool = True             # nationality/visa/funding eligibility


def profile_multiplier(p: ProfileInputs) -> float:
    """How much better or worse than an average applicant this profile is."""
    if not p.eligible or not p.meets_hard_requirements:
        return 0.0

    # Topic fit dominates. A near-identical thesis is the single strongest
    # signal a supervisor responds to.
    m = 0.35 + 3.4 * (p.topic_similarity ** 1.5)
    m *= 0.75 + 0.5 * p.method_overlap

    if p.has_publications:
        m *= 1.45
    if not p.degree_match:
        m *= 0.6

    return max(0.05, min(5.0, m))


# ---------------------------------------------------------------------------
# Supervisor receptivity
#
# NOT an acceptance rate. Per-supervisor admission statistics are not published
# by any institution. This models observable receptivity signals only.
# ---------------------------------------------------------------------------

REPLY_MULTIPLIER = {
    "positive": 2.6,    # encouraged you to apply, or offered a call
    "neutral": 1.35,    # replied, pointed at the formal process
    "none_yet": 1.0,    # not contacted, or too early to judge
    "no_reply": 0.72,   # silence after a reasonable window
    "discouraging": 0.25,  # told you the position is effectively filled
}

INTAKE_MULTIPLIER = {
    "recent": 1.3,      # took on PhD students in the last ~2 years
    "unknown": 1.0,
    "none_recent": 0.65,
}

INTERNATIONAL_MULTIPLIER = {
    "yes": 1.25,        # group has supervised international students
    "unknown": 1.0,
    "no": 0.7,
}


@dataclass
class SupervisorInputs:
    reply_state: str = "none_yet"
    recent_intake: str = "unknown"
    supervises_international: str = "unknown"
    group_size: Optional[int] = None
    days_since_contact: Optional[int] = None


def supervisor_multiplier(s: SupervisorInputs) -> float:
    m = REPLY_MULTIPLIER.get(s.reply_state, 1.0)

    # Silence only becomes informative after a fair window.
    if s.reply_state == "no_reply" and (s.days_since_contact or 0) < 10:
        m = 1.0

    m *= INTAKE_MULTIPLIER.get(s.recent_intake, 1.0)
    m *= INTERNATIONAL_MULTIPLIER.get(s.supervises_international, 1.0)

    # Very large groups take more students; very small ones may take none.
    if s.group_size is not None:
        if s.group_size >= 15:
            m *= 1.2
        elif s.group_size <= 3:
            m *= 0.8

    return max(0.1, min(4.0, m))


def supervisor_evidence_count(s: SupervisorInputs) -> int:
    """How many supervisor signals we actually have. Drives the confidence band."""
    n = 0
    if s.reply_state not in ("none_yet",):
        n += 1
    if s.recent_intake != "unknown":
        n += 1
    if s.supervises_international != "unknown":
        n += 1
    if s.group_size is not None:
        n += 1
    return n


# ---------------------------------------------------------------------------
# Combined score
# ---------------------------------------------------------------------------


@dataclass
class ScoreResult:
    probability: float           # 0-100
    low: float                   # 0-100, lower bound of band
    high: float                  # 0-100, upper bound of band
    estimated_applicants: int
    confidence: str              # low | medium | high
    breakdown: dict = field(default_factory=dict)


def score_position(
    competition: CompetitionInputs,
    profile: ProfileInputs,
    supervisor: SupervisorInputs,
) -> ScoreResult:
    applicants = estimate_applicants(competition)
    base = base_odds_from_competition(applicants)
    pm = profile_multiplier(profile)
    sm = supervisor_multiplier(supervisor)

    if pm == 0.0:
        return ScoreResult(
            probability=0.0, low=0.0, high=0.0,
            estimated_applicants=int(round(applicants)),
            confidence="high",
            breakdown={
                "blocked": True,
                "reason": "Not eligible, or a hard requirement is unmet",
                "estimated_applicants": int(round(applicants)),
            },
        )

    odds = base * pm * sm
    p = odds / (1 + odds)

    # Confidence band. Width is driven by how much supervisor evidence we hold
    # and by how uncertain the competition estimate is.
    ev = supervisor_evidence_count(supervisor)
    if ev >= 3:
        conf, spread = "high", 0.28
    elif ev >= 1:
        conf, spread = "medium", 0.45
    else:
        conf, spread = "low", 0.65

    if competition.explicit_applicant_count:
        spread *= 0.75

    low = p * (1 - spread)
    high = min(0.95, p * (1 + spread))

    return ScoreResult(
        probability=round(p * 100, 1),
        low=round(low * 100, 1),
        high=round(high * 100, 1),
        estimated_applicants=int(round(applicants)),
        confidence=conf,
        breakdown={
            "estimated_applicants": int(round(applicants)),
            "base_rate_pct": round(base / (1 + base) * 100, 2),
            "profile_multiplier": round(pm, 2),
            "supervisor_multiplier": round(sm, 2),
            "supervisor_evidence_signals": ev,
            "note": (
                "Supervisor factor models observable receptivity, not a "
                "published acceptance rate. No institution publishes "
                "per-supervisor admission statistics."
            ),
        },
    )


# ---------------------------------------------------------------------------
# Convenience: derive inputs from a scraped position record
# ---------------------------------------------------------------------------

ELITE = {"oxford", "cambridge", "mit", "eth zurich", "imperial", "epfl",
         "karolinska", "kaist", "nus", "univ of tokyo"}
STRONG = {"edinburgh", "glasgow", "manchester", "bristol", "ucl", "kcl",
          "king's college", "tu delft", "tu munich", "kth", "aalto",
          "twente", "copenhagen", "amsterdam", "toronto", "melbourne",
          "dtu", "wageningen", "bath", "sheffield", "leeds", "reading"}


def infer_uni_tier(university: str) -> str:
    u = (university or "").lower()
    if any(k in u for k in ELITE):
        return "elite"
    if any(k in u for k in STRONG):
        return "strong"
    return "mid"


HOT_TERMS = ("llm", "agentic", "generative", "foundation model", "transformer")
WARM_TERMS = ("deep learning", "computer vision", "reinforcement")


def infer_field_heat(topic: str) -> str:
    t = (topic or "").lower()
    if any(k in t for k in HOT_TERMS):
        return "very_high"
    if any(k in t for k in WARM_TERMS):
        return "high"
    return "moderate"
