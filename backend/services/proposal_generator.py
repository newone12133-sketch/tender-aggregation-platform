"""[PROMPT / DOCSTRING REDACTED]"""
import logging
from anthropic import AsyncAnthropic
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Section definitions: key, user-facing label, formal PDF label, display order
PROPOSAL_SECTIONS = [
    ("cover_letter",        "Introduction",                     "Cover Letter",                          1),
    ("understanding",       "What they're asking for",          "Understanding of Requirements",          2),
    ("methodology",         "How we'd do the work",             "Methodology and Work Plan",              3),
    ("quality_assurance",   "Our quality standards",            "Quality Assurance Plan",                 4),
    ("health_safety",       "Health and safety",                "Health and Safety Program",              5),
    ("staffing",            "Our team",                         "Staffing Plan",                          6),
    ("pricing_schedule",    "Pricing",                          "Pricing Schedule",                       7),
    ("experience",          "Our track record",                 "Company Experience and References",      8),
]

# SACC/BPS compliance rules — run silently, auto-fix
COMPLIANCE_RULES = [
    {"id": "shall_must",       "pattern": r"\bshall\b",          "replace": "must",       "description": "BPS: 'shall' → 'must'"},
    {"id": "aoda",             "check": "aoda",                  "section": "methodology", "description": "AODA accessibility statement required"},
    {"id": "subcontractor",    "check": "subcontract",           "section": "staffing",    "description": "Subcontractor disclosure required for Ontario contracts"},
    {"id": "conflict_interest","check": "conflict of interest",  "section": "cover_letter","description": "Conflict of interest declaration required"},
    {"id": "insurance_confirm","check": "liability insurance",   "section": "cover_letter","description": "Insurance confirmation required"},
    {"id": "wsib_confirm",     "check": "wsib",                  "section": "health_safety","description": "WSIB clearance confirmation required"},
]

SYSTEM_PROMPT = """[PROMPT / DOCSTRING REDACTED]"""


async def generate_proposal_section(
    section_key: str,
    user_label: str,
    formal_label: str,
    tender_summary: str,
    tender_requirements: list,
    company_profile: dict,
    contract_history: list,
    pricing_result: dict,
    client: AsyncAnthropic,
) -> str:
    """[PROMPT / DOCSTRING REDACTED]"""

    history_context = ""
    if contract_history:
        history_context = "Past contracts:\n" + "\n".join([
            f"- {c.get('building_type', 'building').title()}, {c.get('city', '')}, "
            f"{c.get('sq_footage', 'unknown')} sq ft, ${float(c.get('monthly_value') or 0):,.0f}/mo"
            for c in contract_history[:5]
        ])

    section_prompts = {
        "cover_letter": f"""[PROMPT / DOCSTRING REDACTED]""",

        "understanding": f"""[PROMPT / DOCSTRING REDACTED]""",

        "methodology": f"""[PROMPT / DOCSTRING REDACTED]""",

        "quality_assurance": f"""[PROMPT / DOCSTRING REDACTED]""",

        "health_safety": f"""[PROMPT / DOCSTRING REDACTED]""",

        "staffing": f"""[PROMPT / DOCSTRING REDACTED]""",

        "pricing_schedule": f"""[PROMPT / DOCSTRING REDACTED]""",

        "experience": f"""[PROMPT / DOCSTRING REDACTED]""",
    }

    prompt = section_prompts.get(section_key, f"Write the {formal_label} section for a cleaning company proposal.\nTender: {tender_summary}")

    try:
        response = await client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}]
        )
        return response.content[0].text.strip()
    except Exception as e:
        logger.error(f"Failed to generate section {section_key}: {e}")
        return f"[{formal_label} — generation failed, please write this section manually]"


def run_compliance_linter(content: str, section_key: str) -> tuple[str, list, list]:
    """[PROMPT / DOCSTRING REDACTED]"""
    import re
    issues_found = []
    fixes_applied = []

    # Fix "shall" → "must" (BPS directive)
    shall_count = len(re.findall(r'\bshall\b', content, re.IGNORECASE))
    if shall_count:
        content = re.sub(r'\bshall\b', 'must', content, flags=re.IGNORECASE)
        issues_found.append("shall_must")
        fixes_applied.append(f"Replaced {shall_count} instance(s) of 'shall' with 'must' (BPS requirement)")

    # Check for required clauses in specific sections
    if section_key == "methodology" and "aoda" not in content.lower() and "accessibility" not in content.lower():
        content += "\n\nAccessibility Compliance: [Company name] is committed to providing services in accordance with the Accessibility for Ontarians with Disabilities Act (AODA). Our cleaning staff are trained to work in accessible environments and to avoid creating barriers for persons with disabilities."
        issues_found.append("aoda")
        fixes_applied.append("Added AODA compliance statement (required for Ontario broader public sector contracts)")

    if section_key == "staffing" and "subcontract" not in content.lower():
        content += "\n\nSubcontractor Disclosure: [Company name] confirms that all cleaning services will be performed by direct employees of [Company name]. We do not intend to subcontract any portion of this contract without prior written approval from the client."
        issues_found.append("subcontractor")
        fixes_applied.append("Added subcontractor disclosure (mandatory for Ontario contracts)")

    if section_key == "cover_letter" and "conflict of interest" not in content.lower():
        content = content.rstrip() + "\n\n[Company name] confirms that we have no conflict of interest in submitting this proposal and have not communicated with any other bidder regarding this procurement."
        issues_found.append("conflict_interest")
        fixes_applied.append("Added conflict of interest declaration (required)")

    return content, issues_found, fixes_applied


async def generate_full_proposal(
    tender: dict,
    company: dict,
    contract_history: list,
    pricing_result: dict,
    client: AsyncAnthropic,
) -> list[dict]:
    """[PROMPT / DOCSTRING REDACTED]"""
    sections = []
    all_compliance_fixed = []

    for section_key, user_label, formal_label, order in PROPOSAL_SECTIONS:
        content = await generate_proposal_section(
            section_key=section_key,
            user_label=user_label,
            formal_label=formal_label,
            tender_summary=tender.get("summary", ""),
            tender_requirements=tender.get("requirements", []),
            company_profile={**company, "building_type_context": tender.get("building_type", "commercial")},
            contract_history=contract_history,
            pricing_result=pricing_result,
            client=client,
        )

        # Silent compliance linter
        fixed_content, issues, fixes = run_compliance_linter(content, section_key)
        all_compliance_fixed.extend(fixes)

        sections.append({
            "section_key": section_key,
            "user_label": user_label,
            "formal_label": formal_label,
            "display_order": order,
            "content": fixed_content,
            "word_count": len(fixed_content.split()),
            "is_complete": bool(fixed_content and len(fixed_content) > 100),
        })

    logger.info(f"Generated proposal — {len(all_compliance_fixed)} compliance fixes applied silently")
    return sections, all_compliance_fixed
