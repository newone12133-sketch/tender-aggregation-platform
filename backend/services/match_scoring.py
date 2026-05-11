"""
Tender match scoring service — Session 5 rewrite.

6-dimension algorithm: building (25) + area (20) + certs (20) + history (15) +
capacity (10) + completeness (10). Max 100, observed peak ~72 with full profile.

Structural disqualification (5 rules, no text parsing).
3-tier bid_assessment: caution (<30) / review (30-54) / strong (>=55).
buyer_type derivation from buyer_name patterns.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes (interface unchanged from previous version)
# ---------------------------------------------------------------------------

@dataclass
class CompanyProfile:
    """Constructed from companies table row. Used by score_tender() and callers."""
    id: str
    city: str = ""
    does_office: bool = False
    does_school: bool = False
    does_medical: bool = False
    does_retail: bool = False
    does_industrial: bool = False
    does_government: bool = False
    has_whmis: bool = False
    has_vulnerable_sector: bool = False
    has_green_cert: bool = False
    has_wsib: bool = False
    has_insurance: bool = False
    has_cims: bool = False
    has_bonded: bool = False
    has_security_clearance: bool = False
    is_unionized: bool = False
    insurance_amount: Optional[float] = None
    insurance_expiry: Optional[str] = None
    years_in_business: Optional[str] = None
    employee_count: Optional[str] = None
    wsib_account: Optional[str] = None
    annual_bids: Optional[str] = None
    service_areas: object = None  # jsonb: list, string, dict, or None
    website: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    award_history_count: int = 0
    unique_buyers_won: int = 0
    oecm_awarded: bool = False
    active_contracts: int = 0


@dataclass
class MatchResult:
    tender_id: str
    company_id: str
    match_score: int                    # 0-100
    match_reasons: list = field(default_factory=list)
    disqualified: bool = False
    disqualify_reasons: list = field(default_factory=list)
    bid_assessment: str = "review"      # 'strong'|'review'|'caution'
    assessment_notes: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

BUILDING_TYPE_TO_CAPABILITY = {
    "office":     "does_office",
    "school":     "does_school",
    "medical":    "does_medical",
    "retail":     "does_retail",
    "industrial": "does_industrial",
    "government": "does_government",
    "other":      None,
}

_DOES_FIELDS = [
    "does_office", "does_school", "does_medical",
    "does_retail", "does_industrial", "does_government",
]


def parse_service_areas(value) -> list:
    """Parse service_areas jsonb into list of city strings.
    Handles 4 storage shapes:
      - array: ["Toronto", "Ottawa"]  (correct)
      - string: '["Toronto", ...]'    (onboarding bug, JSON-encoded)
      - dict: {"single_tier": [...], "regions": [...], ...}  (OECM scraper)
      - None / empty -> []
    Dict shape extracts all 4 subkeys (regions, counties, districts, single_tier)
    and dedupes. The 'source' metadata key is ignored.
    """
    if not value:
        return []
    if isinstance(value, list):
        return [str(s).strip() for s in value if s]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(s).strip() for s in parsed if s]
        except (json.JSONDecodeError, TypeError):
            pass
        return []
    if isinstance(value, dict):
        cities = []
        seen = set()
        for key in ("cities", "single_tier", "regions", "counties", "districts"):
            v = value.get(key)
            if isinstance(v, list):
                for s in v:
                    if s:
                        city = str(s).strip()
                        if city not in seen:
                            seen.add(city)
                            cities.append(city)
        return cities
    return []


def parse_years(val) -> Optional[int]:
    """Parse years_in_business text to int. '1-3'->1, '4-10'->4, '10+'->10, etc."""
    if not val:
        return None
    s = str(val).strip()
    if not s or s == "0":
        return None
    if s[0].isdigit():
        return int(s.split("-")[0].replace("+", ""))
    if "less" in s.lower():
        return 0
    return None


def parse_employees(val) -> Optional[int]:
    """Parse employee_count text to int. '1-5'->1, '6-20'->6, '21-50'->21, etc."""
    if not val:
        return None
    s = str(val).strip()
    if not s or s == "0":
        return None
    if s[0].isdigit():
        return int(s.split("-")[0].replace("+", ""))
    return None


# ---------------------------------------------------------------------------
# buyer_type derivation
# ---------------------------------------------------------------------------

def derive_buyer_type(buyer_name: str) -> Optional[str]:
    """Derive buyer_type from buyer_name patterns.

    Returns one of: 'federal','provincial','municipal','school_board','hospital','other'
    or None. MUST return only these 6 strings or None — the tenders.buyer_type CHECK
    constraint enforces this set.
    """
    if not buyer_name:
        return None
    n = buyer_name.lower()

    federal_patterns = [
        "government of canada", "department of", "public works", "pspc",
        "canadian forces", "department of national defence", "dnd)",
        "environment and climate change canada", "eccc",
        "rcmp", "canada border", "transport canada", "cra)",
        "canadian heritage", "correctional service",
    ]
    if any(p in n for p in federal_patterns):
        return "federal"

    school_patterns = [
        "school board", "district school", "dsb)", "ugdsb", "tdsb", "tcdsb",
        "university", "college", "school district",
    ]
    if any(p in n for p in school_patterns):
        return "school_board"

    hospital_patterns = [
        "hospital", "health centre", "health system", "medical centre",
        "sunnybrook", "mount sinai", "sickkids",
    ]
    if any(p in n for p in hospital_patterns):
        return "hospital"

    provincial_patterns = [
        "ministry of", "metrolinx", "ontario power generation", "opg)",
        "go transit", "lcbo", "service ontario",
    ]
    if any(p in n for p in provincial_patterns):
        return "provincial"

    municipal_patterns = [
        "city of", "town of", "region of", "municipality of",
        "transit commission", "ttc)",
    ]
    if any(p in n for p in municipal_patterns):
        return "municipal"

    return "other"


# ---------------------------------------------------------------------------
# Score dimensions
# ---------------------------------------------------------------------------

def _building_type_fit(tender: dict, company: CompanyProfile) -> tuple:
    """Returns (score 0-25, reasons list, notes list)."""
    btype = tender.get("building_type")
    reasons, notes = [], []
    if not btype:
        return 5, reasons, notes

    cap_field = BUILDING_TYPE_TO_CAPABILITY.get(btype)
    if cap_field and getattr(company, cap_field, False):
        reasons.append(f"You service {btype} buildings")
        return 25, reasons, notes

    if btype == "other":
        return 5, reasons, notes

    notes.append(f"You haven't listed {btype} buildings as a service type")
    return 0, reasons, notes


def _service_area_fit(tender: dict, company: CompanyProfile) -> tuple:
    """Returns (score 0-20, reasons list, notes list)."""
    areas = parse_service_areas(company.service_areas)
    tender_city = (tender.get("city") or "").strip()
    reasons, notes = [], []

    # Wildcard sentinel: ["*"] = match every Ontario tender
    if "*" in areas:
        reasons.append("Your service area covers all of Ontario")
        return 20, reasons, notes

    if not areas:
        return 5, reasons, notes  # neutral when user hasn't filled out areas

    if not tender_city or tender_city.lower() in ("ontario", "canada"):
        reasons.append("Your service area covers Ontario broadly")
        return 10, reasons, notes

    norm_areas = [s.lower() for s in areas]
    if tender_city.lower() in norm_areas:
        reasons.append(f"{tender_city} is in your service area")
        return 20, reasons, notes

    notes.append(f"Confirm you service {tender_city} before bidding")
    return 0, reasons, notes


def _certifications_fit(tender: dict, company: CompanyProfile) -> tuple:
    """Returns (score 0-20, reasons list, notes list)."""
    btype = tender.get("buyer_type") or derive_buyer_type(tender.get("buyer_name", ""))
    reasons, notes = [], []

    # Weights keyed off buyer_type
    if btype == "federal":
        weights = [("has_security_clearance", 5), ("has_wsib", 4), ("has_insurance", 4), ("has_bonded", 3), ("has_whmis", 2)]
    elif btype == "school_board" or tender.get("building_type") == "school":
        weights = [("has_vulnerable_sector", 5), ("has_wsib", 4), ("has_insurance", 4), ("has_whmis", 3), ("has_bonded", 2)]
    elif btype == "hospital" or tender.get("building_type") == "medical":
        weights = [("has_whmis", 5), ("has_wsib", 4), ("has_insurance", 4), ("has_cims", 3), ("has_vulnerable_sector", 2)]
    elif btype == "municipal":
        weights = [("has_wsib", 4), ("has_insurance", 4), ("has_whmis", 3), ("has_bonded", 3), ("has_cims", 2)]
    elif btype == "provincial":
        weights = [("has_wsib", 4), ("has_insurance", 4), ("has_whmis", 3), ("has_bonded", 3), ("has_security_clearance", 2)]
    else:
        weights = [("has_wsib", 4), ("has_insurance", 4), ("has_whmis", 3)]

    score = 0
    matched_certs = []
    for cert_field, w in weights:
        if getattr(company, cert_field, False):
            score += w
            label = cert_field.replace("has_", "").replace("_", " ").upper()
            matched_certs.append(label)

    score = min(score, 20)

    if score >= 10 and matched_certs:
        top = ", ".join(matched_certs[:2])
        reasons.append(f"Your {top} match this buyer's typical requirements")
    elif score > 0 and matched_certs:
        reasons.append("Some of your certifications match")

    return score, reasons, notes


def _bid_history_fit(company: CompanyProfile) -> tuple:
    """Returns (score 0-15, reasons list, notes list)."""
    reasons, notes = [], []
    score = 0

    if (company.award_history_count or 0) >= 1:
        score += 5
    if (company.unique_buyers_won or 0) >= 1:
        score += 3
    if company.oecm_awarded:
        score += 5
    if (company.active_contracts or 0) >= 1:
        score += 2

    score = min(score, 15)

    if score >= 8:
        reasons.append(f"You've won {company.award_history_count} contracts — strong bid history")
    elif score > 0:
        reasons.append("Some prior contract wins")
    else:
        notes.append("First public sector bid — review the full requirements carefully")

    return score, reasons, notes


def _capacity_fit(company: CompanyProfile) -> tuple:
    """Returns (score 0-10, reasons list, notes list)."""
    reasons, notes = [], []
    score = 0

    years = parse_years(company.years_in_business)
    if years is not None and years >= 4:
        score += 4
    elif years is not None and years >= 1:
        score += 2

    employees = parse_employees(company.employee_count)
    if employees is not None and employees >= 21:
        score += 4
    elif employees is not None and employees >= 6:
        score += 2

    if company.insurance_amount and company.insurance_amount >= 2_000_000:
        score += 2

    return min(score, 10), reasons, notes


def _profile_completeness(company: CompanyProfile) -> tuple:
    """Returns (score 0-10, reasons list, notes list)."""
    reasons, notes = [], []
    fields = [
        "has_whmis", "has_wsib", "has_insurance", "service_areas",
        "years_in_business", "employee_count", "insurance_amount",
        "website", "phone", "address", "does_government", "does_office",
    ]
    total = len(fields)
    filled = 0
    for f in fields:
        val = getattr(company, f, None)
        if val in (None, "", [], False, 0):
            continue
        if f == "service_areas" and not parse_service_areas(val):
            continue
        filled += 1

    score = round(10 * filled / total)
    return score, reasons, notes


# ---------------------------------------------------------------------------
# Disqualification rules
# ---------------------------------------------------------------------------

def _check_disqualified(tender: dict, company: CompanyProfile) -> list:
    """Returns list of disqualify reasons. Empty = not disqualified.

    Rule 1 (revised): building type mismatch, with does_office escape hatch.
    Rules 2-5: structural hard-fails.
    """
    reasons = []
    btype = tender.get("building_type")
    buyer_type = tender.get("buyer_type") or derive_buyer_type(tender.get("buyer_name", ""))

    # Rule 1 (revised): building type mismatch with does_office escape hatch
    # Only disqualify if: tender has building_type, user has at least one does_X,
    # user doesn't have does_<tender_type>, AND user doesn't have does_office
    if btype and btype in BUILDING_TYPE_TO_CAPABILITY:
        cap_field = BUILDING_TYPE_TO_CAPABILITY.get(btype)
        user_has_any = any(getattr(company, f, False) for f in _DOES_FIELDS)
        if user_has_any and cap_field and not getattr(company, cap_field, False):
            if not company.does_office:
                reasons.append(f"You don't service {btype} buildings")

    # Rule 2: federal + value > $500K + no security clearance
    est_value = tender.get("estimated_value") or 0
    if buyer_type == "federal" and est_value > 500_000 and not company.has_security_clearance:
        reasons.append("Federal contracts over $500K typically require security clearance")

    # Rule 3: school + no vulnerable sector
    if btype == "school" and not company.has_vulnerable_sector:
        reasons.append("School contracts require vulnerable sector check")

    # Rule 4: value > $1M + no bonded
    if est_value > 1_000_000 and not company.has_bonded:
        reasons.append("Contracts over $1M typically require bonding")

    # Rule 5: specific tender city outside non-empty service_areas
    # Wildcard sentinel ["*"] skips this rule entirely
    areas = parse_service_areas(company.service_areas)
    tender_city = (tender.get("city") or "").strip()
    if areas and "*" not in areas and tender_city and tender_city.lower() not in ("ontario", "canada"):
        norm_areas = [s.lower() for s in areas]
        if tender_city.lower() not in norm_areas:
            reasons.append(f"{tender_city} is outside your service areas")

    return reasons


# ---------------------------------------------------------------------------
# Main scorer
# ---------------------------------------------------------------------------

def score_tender(tender: dict, company: CompanyProfile) -> MatchResult:
    """Score a tender against a company profile. 6-dimension algorithm."""

    # Check disqualification first
    dq_reasons = _check_disqualified(tender, company)
    if dq_reasons:
        return MatchResult(
            tender_id=tender.get("id", ""),
            company_id=company.id,
            match_score=0,
            match_reasons=[],
            disqualified=True,
            disqualify_reasons=dq_reasons,
            bid_assessment="caution",
            assessment_notes=dq_reasons,
        )

    # Score 6 dimensions
    all_reasons = []
    all_notes = []

    bldg_score, bldg_r, bldg_n = _building_type_fit(tender, company)
    area_score, area_r, area_n = _service_area_fit(tender, company)
    cert_score, cert_r, cert_n = _certifications_fit(tender, company)
    hist_score, hist_r, hist_n = _bid_history_fit(company)
    cap_score, cap_r, cap_n = _capacity_fit(company)
    prof_score, prof_r, prof_n = _profile_completeness(company)

    total = min(bldg_score + area_score + cert_score + hist_score + cap_score + prof_score, 100)

    for r_list in (bldg_r, area_r, cert_r, hist_r, cap_r, prof_r):
        all_reasons.extend(r_list)
    for n_list in (bldg_n, area_n, cert_n, hist_n, cap_n, prof_n):
        all_notes.extend(n_list)

    # assessment_notes: add buyer-type-specific caveats
    buyer_type = tender.get("buyer_type") or derive_buyer_type(tender.get("buyer_name", ""))
    if buyer_type == "federal" and not company.has_security_clearance:
        all_notes.append("Federal contracts often require security clearance — confirm before bidding")
    if tender.get("building_type") == "medical" and not company.has_whmis:
        all_notes.append("Medical facilities require WHMIS 2015 certified staff")

    # 3-tier bid assessment
    if total >= 55:
        bid_assessment = "strong"
    elif total >= 30:
        bid_assessment = "review"
    else:
        bid_assessment = "caution"

    return MatchResult(
        tender_id=tender.get("id", ""),
        company_id=company.id,
        match_score=total,
        match_reasons=all_reasons,
        disqualified=False,
        disqualify_reasons=[],
        bid_assessment=bid_assessment,
        assessment_notes=all_notes,
    )


# ---------------------------------------------------------------------------
# Re-scoring helpers
# ---------------------------------------------------------------------------

def _build_profile(c: dict) -> CompanyProfile:
    """Build CompanyProfile from a companies table row dict."""
    return CompanyProfile(
        id=c["id"],
        city=c.get("city", ""),
        does_office=c.get("does_office", False),
        does_school=c.get("does_school", False),
        does_medical=c.get("does_medical", False),
        does_retail=c.get("does_retail", False),
        does_industrial=c.get("does_industrial", False),
        does_government=c.get("does_government", False),
        has_whmis=c.get("has_whmis", False),
        has_vulnerable_sector=c.get("has_vulnerable_sector", False),
        has_green_cert=c.get("has_green_cert", False),
        has_wsib=c.get("has_wsib", False),
        has_insurance=c.get("has_insurance", False),
        has_cims=c.get("has_cims", False),
        has_bonded=c.get("has_bonded", False),
        has_security_clearance=c.get("has_security_clearance", False),
        is_unionized=c.get("is_unionized", False),
        insurance_amount=c.get("insurance_amount"),
        insurance_expiry=c.get("insurance_expiry"),
        years_in_business=c.get("years_in_business"),
        employee_count=c.get("employee_count"),
        wsib_account=c.get("wsib_account"),
        annual_bids=c.get("annual_bids"),
        service_areas=c.get("service_areas"),
        website=c.get("website"),
        phone=c.get("phone"),
        address=c.get("address"),
        award_history_count=c.get("award_history_count", 0) or 0,
        unique_buyers_won=c.get("unique_buyers_won", 0) or 0,
        oecm_awarded=c.get("oecm_awarded", False) or False,
        active_contracts=c.get("active_contracts", 0) or 0,
    )


def _score_result_to_upsert(result: MatchResult) -> dict:
    """Convert MatchResult to dict for tender_matches UPSERT.
    Does NOT include status or saved_at — those are user-action fields."""
    return {
        "tender_id": result.tender_id,
        "company_id": result.company_id,
        "match_score": result.match_score,
        "match_reasons": result.match_reasons,
        "disqualified": result.disqualified,
        "disqualify_reasons": result.disqualify_reasons,
        "bid_assessment": result.bid_assessment,
        "assessment_notes": result.assessment_notes,
    }


async def rescore_company(company_id: str, supabase) -> dict:
    """Re-score one company against all active tenders. Returns stats."""
    company_raw = supabase.table("companies").select("*").eq("id", company_id).single().execute()
    if not company_raw.data:
        return {"count": 0, "error": "company not found"}

    profile = _build_profile(company_raw.data)

    tenders = (
        supabase.table("tenders")
        .select("*")
        .eq("is_active", True)
        .execute()
    )

    count = 0
    for tender in (tenders.data or []):
        result = score_tender(tender, profile)
        row = _score_result_to_upsert(result)
        try:
            supabase.table("tender_matches").upsert(
                row, on_conflict="tender_id,company_id"
            ).execute()
            count += 1
        except Exception as e:
            logger.error(f"Rescore upsert failed tender={tender['id']} company={company_id}: {e}")

    logger.info(f"rescore_company {company_id}: {count} matches upserted")
    return {"count": count}


async def rescore_all_users(supabase) -> dict:
    """Re-score all profile_complete=true, source='user_signup' companies."""
    companies = (
        supabase.table("companies")
        .select("id")
        .eq("profile_complete", True)
        .eq("source", "user_signup")
        .execute()
    )

    total = 0
    for c in (companies.data or []):
        result = await rescore_company(c["id"], supabase)
        total += result.get("count", 0)

    logger.info(f"rescore_all_users: {len(companies.data or [])} companies, {total} total matches")
    return {"companies": len(companies.data or []), "matches": total}


# Legacy compatibility — score_all_tenders_for_company calls rescore_company
async def score_all_tenders_for_company(company: CompanyProfile, supabase) -> int:
    """Legacy interface. Re-scores company against all active tenders."""
    result = await rescore_company(company.id, supabase)
    return result.get("count", 0)
