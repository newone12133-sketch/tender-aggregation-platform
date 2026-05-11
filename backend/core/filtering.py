"""
Canonical cleaning-tender filter — single source of truth.

All scrapers import from here instead of defining their own keyword lists.
Based on tender_scraper.py's implementation (the most comprehensive as of 2026-05-01).
"""

# ---------------------------------------------------------------------------
# Positive keywords — title or description must contain one of these
# ---------------------------------------------------------------------------

CLEANING_KEYWORDS = [
    "janitorial", "custodial", "cleaning service", "cleaning services",
    "housekeeping", "building cleaning", "office cleaning", "facility cleaning",
    "floor cleaning", "window cleaning", "sanitation service", "sanitation services",
    "pressure washing", "power washing", "environmental cleaning",
    "washroom cleaning", "carpet cleaning", "hard floor", "floor care",
    "nettoyage", "conciergerie", "entretien menager", "entretien ménager",
    "floor stripping", "strip and wax", "commercial cleaning", "janitorial services",
    "caretaking", "caretaker", "porter service", "portering",
    "washroom service", "washroom supply", "washroom maintenance",
    "mat rental", "mat service",
    "window washing", "exterior cleaning",
    "disinfection service", "sanitization service", "decontamination",
    "floor waxing",
    "carpet care", "upholstery cleaning",
    "deep clean", "post-construction clean", "construction cleaning",
    "arena cleaning", "gym cleaning",
    "infection prevention", "infection control",
    "linen service", "linen services",
    "laundry service", "laundry services",
    "uniform rental", "uniform service",
    "grease trap cleaning",
    "hood cleaning", "kitchen exhaust cleaning",
    "biohazard clean", "trauma clean",
    "waste receptacle cleaning", "bin cleaning",
    # duct cleaning / exhaust cleaning removed — HVAC scope, not janitorial
    # Additional cleaning terms
    "steam cleaning", "power scrub",
    "restroom cleaning", "restroom service", "restroom maintenance",
    "sanitizing service", "sanitizing services",
    "cleaning contract",
    "building service worker",
    # property maintenance service(s) removed — generic non-janitorial
    "building maintenance service", "building maintenance services",
    "facility maintenance service", "facility maintenance services",
    # Facility management / integrated facility management
    "facility management", "facilities management",
    "building operations",
    "integrated facility",
    "cleaning and maintenance", "maintenance and cleaning",
    # French terms (bilingual Ontario municipalities)
    "entretien des bâtiments", "entretien des batiments",
    "nettoyage de bureau",
    "services d'entretien",
]

# ---------------------------------------------------------------------------
# Exclude words — if ANY of these appear, reject the tender
# ---------------------------------------------------------------------------

EXCLUDE_WORDS = [
    "electrical", "mechanical", "plumbing", "hvac", "roofing", "demolition",
    "it service", "software", "security guard", "snow removal", "landscaping",
    "pest control", "waste collection", "cleaning compound", "cleaning kit",
    "cleaning product", "cleaning supply", "cleaning chemical", "water treatment",
    "sewer", "storm drain", "graffiti", "street sweep", "road clean", "pool clean",
    "equipment clean", "filter clean", "supply of cleaning", "car wash",
    "aircraft", "vessel", "weapons", "ammunition",
    "catch basin", "custodial equipment", "custodial supplies",
    "cleaning supplies", "grease interceptor", "decontamination unit",
    "auto detailing", "mobile detailing",
    "pavement marking", "road marking", "line painting",
    "elevator maintenance", "generator maintenance",
    "thermoplastic", "lead remediation",
    "aircraft lavatory", "vessel cleaning",
    "grass cutting", "grass mowing", "lawn mowing",
    "biogas",
    "vor prequalification", "standing offer",
    "sewer cleaning",
    "floor refinishing",
    "duct cleaning", "exhaust cleaning",
    "property maintenance service",
]

# ---------------------------------------------------------------------------
# Construction exclude — reject construction/renovation tenders UNLESS they
# explicitly mention janitorial/custodial/housekeeping/cleaning service
# ---------------------------------------------------------------------------

CONSTRUCTION_EXCLUDE = [
    "renovation", "renovations", "alteration", "alterations",
    "construction", "demolition", "remodel",
    "installation", "replacement", "upgrade", "upgrades",
    "millwork", "carpentry", "plumbing", "electrical",
    "hvac", "roofing", "flooring",
    "supply and deliv", "supply & deliv",
]

_EXPLICIT_CLEANING = [
    "janitorial", "custodial", "housekeeping",
    "cleaning service", "cleaning services",
    "caretaking", "caretaker",
]


# ---------------------------------------------------------------------------
# Hard deny — reject even when _EXPLICIT_CLEANING matches, UNLESS a strong
# janitorial signal (janitorial/custodial/housekeeping) is also present.
# ---------------------------------------------------------------------------

_HARD_DENY = [
    "duct cleaning", "exhaust cleaning",   # HVAC scope
    "biogas",
    "floor refinishing",
]


def is_cleaning(title: str, description: str = "") -> bool:
    """Return True if title+description indicate a cleaning/janitorial tender."""
    text = (title + " " + description).lower()
    # Hard deny — always reject unless a strong janitorial signal co-occurs
    if any(deny in text for deny in _HARD_DENY):
        if not any(kw in text for kw in ("janitorial", "custodial", "housekeeping")):
            return False
    # Explicit cleaning terms always pass (override all excludes)
    if any(kw in text for kw in _EXPLICIT_CLEANING):
        return True
    if any(ex in text for ex in EXCLUDE_WORDS):
        return False
    if not any(kw in text for kw in CLEANING_KEYWORDS):
        return False
    # Reject construction/renovation unless explicitly cleaning service
    if any(ex in text for ex in CONSTRUCTION_EXCLUDE):
        if not any(kw in text for kw in _EXPLICIT_CLEANING):
            return False
    return True
