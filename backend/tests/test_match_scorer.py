"""Unit tests for Session 5 match scoring algorithm.

Tests 6 scoring dimensions, 5 disqualification rules, 3-tier bid_assessment,
buyer_type derivation, and 5 sanity-check predictions from Gate A.
"""
import os
import sys

os.environ.setdefault("ANTHROPIC_API_KEY", "test-dummy")
os.environ.setdefault("SUPABASE_URL", "https://test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test-dummy")
os.environ.setdefault("CLERK_FRONTEND_API_URL", "https://test.clerk.dev")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from services.match_scoring import (
    CompanyProfile, MatchResult, score_tender,
    parse_service_areas, parse_years, parse_employees,
    derive_buyer_type,
    _building_type_fit, _service_area_fit, _certifications_fit,
    _bid_history_fit, _capacity_fit, _profile_completeness,
    _check_disqualified,
)


# ---------------------------------------------------------------------------
# Test fixtures — real profile data from production
# ---------------------------------------------------------------------------

def _test_signup_profile():
    """877154 Ontario inc — full profile, 15 service areas, most certs."""
    return CompanyProfile(
        id="5c358154-973e-41c1-8216-0d43b8a45ded",
        city="Mississauga",
        does_office=True, does_school=True, does_medical=True,
        does_retail=True, does_industrial=True, does_government=True,
        has_whmis=True, has_vulnerable_sector=False, has_green_cert=False,
        has_wsib=True, has_insurance=True, has_cims=True,
        has_bonded=True, has_security_clearance=True,
        years_in_business="1-3", employee_count="1-5",
        service_areas=["Mississauga", "Toronto", "Brampton", "Ottawa",
                       "Hamilton", "Vaughan", "Richmond Hill", "London",
                       "Oakville", "Kingston", "Guelph", "Cambridge",
                       "Oshawa", "Burlington", "Barrie"],
    )


def _whitby_profile():
    """rs (Whitby) — minimal profile, does_office only, no certs."""
    return CompanyProfile(
        id="37990389-cd62-46ee-8678-1d6b2dbc2fba",
        does_office=True,
    )


def _leitrim_tender():
    return {
        "id": "a5fd6811-leitrim",
        "title": "EJ196-260830 Janitorial Cleaning Services CFS Leitrim",
        "building_type": "government",
        "buyer_name": "Department of Public Works and Government Services (PSPC)",
        "buyer_type": None,  # will be derived
        "city": "Ontario",
        "estimated_value": None,
        "is_active": True,
    }


def _window_tender():
    return {
        "id": "b4d118e6-window",
        "title": "Window Cleaning Services for Various Buildings",
        "building_type": "government",
        "buyer_name": "University of Western Ontario",
        "buyer_type": None,
        "city": "London",
        "estimated_value": None,
        "is_active": True,
    }


def _care_tender():
    return {
        "id": "9f28dc9b-care",
        "title": "Centre for Atmospheric Research Experiments (CARE) Janitorial Contract",
        "building_type": "government",
        "buyer_name": "Department of the Environment (ECCC )",
        "buyer_type": None,
        "city": "Burlington",
        "estimated_value": None,
        "is_active": True,
    }


# ---------------------------------------------------------------------------
# parse_service_areas
# ---------------------------------------------------------------------------

class TestParseServiceAreas:
    def test_array(self):
        assert parse_service_areas(["Toronto", "Ottawa"]) == ["Toronto", "Ottawa"]

    def test_json_string(self):
        # The onboarding bug case
        assert parse_service_areas('["Toronto", "Ottawa"]') == ["Toronto", "Ottawa"]

    def test_dict_single_tier(self):
        assert parse_service_areas({"single_tier": ["Toronto"]}) == ["Toronto"]

    def test_none(self):
        assert parse_service_areas(None) == []

    def test_empty_list(self):
        assert parse_service_areas([]) == []

    def test_empty_string(self):
        assert parse_service_areas("") == []

    def test_malformed_json(self):
        assert parse_service_areas("{bad json") == []


class TestParseYears:
    def test_range(self):
        assert parse_years("1-3") == 1
        assert parse_years("4-10") == 4

    def test_plus(self):
        assert parse_years("10+") == 10

    def test_none(self):
        assert parse_years(None) is None

    def test_empty(self):
        assert parse_years("") is None


class TestParseEmployees:
    def test_range(self):
        assert parse_employees("1-5") == 1
        assert parse_employees("6-20") == 6
        assert parse_employees("21-50") == 21

    def test_none(self):
        assert parse_employees(None) is None


# ---------------------------------------------------------------------------
# derive_buyer_type
# ---------------------------------------------------------------------------

class TestDeriveBuyerType:
    def test_federal_dnd(self):
        assert derive_buyer_type("Department of National Defence (DND)") == "federal"

    def test_federal_pspc(self):
        assert derive_buyer_type("Department of Public Works and Government Services (PSPC)") == "federal"

    def test_federal_eccc(self):
        assert derive_buyer_type("Department of the Environment (ECCC )") == "federal"

    def test_federal_gov_canada(self):
        assert derive_buyer_type("Government of Canada") == "federal"

    def test_school_board_university(self):
        assert derive_buyer_type("University of Western Ontario") == "school_board"

    def test_school_board_tdsb(self):
        assert derive_buyer_type("Toronto District School Board") == "school_board"

    def test_hospital(self):
        assert derive_buyer_type("Sunnybrook Health Sciences Centre") == "hospital"

    def test_municipal(self):
        assert derive_buyer_type("City of Toronto") == "municipal"

    def test_municipal_town(self):
        assert derive_buyer_type("Town of Oakville") == "municipal"

    def test_provincial(self):
        assert derive_buyer_type("Ministry of Transportation") == "provincial"

    def test_other(self):
        assert derive_buyer_type("Western University") == "school_board"

    def test_generic_company(self):
        assert derive_buyer_type("Random Company Inc") == "other"

    def test_none(self):
        assert derive_buyer_type(None) is None

    def test_empty(self):
        assert derive_buyer_type("") is None

    def test_all_outputs_schema_legal(self):
        """Every output must be in the schema CHECK constraint set or None."""
        legal = {"federal", "provincial", "municipal", "school_board", "hospital", "other", None}
        names = [
            "Department of National Defence (DND)", "City of Toronto",
            "Ministry of Health", "Sunnybrook Hospital",
            "University of Guelph", "Random Corp", None, "",
            "Town of Whitby", "Region of Peel", "RCMP",
        ]
        for name in names:
            result = derive_buyer_type(name)
            assert result in legal, f"derive_buyer_type({name!r}) returned {result!r} not in schema set"


# ---------------------------------------------------------------------------
# Dimension functions
# ---------------------------------------------------------------------------

class TestBuildingTypeFit:
    def test_match(self):
        score, r, n = _building_type_fit({"building_type": "government"}, _test_signup_profile())
        assert score == 25

    def test_mismatch(self):
        score, r, n = _building_type_fit({"building_type": "government"}, _whitby_profile())
        assert score == 0
        assert any("government" in note for note in n)

    def test_null_type(self):
        score, _, _ = _building_type_fit({"building_type": None}, _whitby_profile())
        assert score == 5

    def test_other_type(self):
        score, _, _ = _building_type_fit({"building_type": "other"}, _whitby_profile())
        assert score == 5


class TestServiceAreaFit:
    def test_city_in_areas(self):
        score, r, _ = _service_area_fit({"city": "London"}, _test_signup_profile())
        assert score == 20
        assert any("London" in reason for reason in r)

    def test_city_not_in_areas(self):
        score, _, n = _service_area_fit({"city": "Thunder Bay"}, _test_signup_profile())
        assert score == 0
        assert any("Thunder Bay" in note for note in n)

    def test_vague_city(self):
        score, _, _ = _service_area_fit({"city": "Ontario"}, _test_signup_profile())
        assert score == 10

    def test_empty_areas_neutral(self):
        score, _, _ = _service_area_fit({"city": "Toronto"}, _whitby_profile())
        assert score == 5


class TestCertificationsFit:
    def test_federal_full_certs(self):
        tender = {"buyer_type": "federal", "building_type": "government", "buyer_name": ""}
        score, r, _ = _certifications_fit(tender, _test_signup_profile())
        # sec_clearance=5, wsib=4, insurance=4, bonded=3, whmis=2 = 18
        assert score == 18

    def test_no_certs(self):
        tender = {"buyer_type": "federal", "building_type": "government", "buyer_name": ""}
        score, _, _ = _certifications_fit(tender, _whitby_profile())
        assert score == 0

    def test_capped_at_20(self):
        tender = {"buyer_type": "other", "building_type": "other", "buyer_name": ""}
        score, _, _ = _certifications_fit(tender, _test_signup_profile())
        assert score <= 20


class TestBidHistoryFit:
    def test_no_history(self):
        score, _, n = _bid_history_fit(_whitby_profile())
        assert score == 0
        assert any("First" in note for note in n)

    def test_with_awards(self):
        p = CompanyProfile(id="test", award_history_count=5, unique_buyers_won=3, oecm_awarded=True)
        score, r, _ = _bid_history_fit(p)
        assert score == 13  # 5+3+5=13
        assert any("won" in reason for reason in r)


class TestCapacityFit:
    def test_minimal(self):
        score, _, _ = _capacity_fit(_whitby_profile())
        assert score == 0

    def test_moderate(self):
        p = CompanyProfile(id="test", years_in_business="1-3", employee_count="1-5")
        score, _, _ = _capacity_fit(p)
        assert score == 2  # years 1-3 = 2, employees 1-5 = 0

    def test_strong(self):
        p = CompanyProfile(id="test", years_in_business="10+", employee_count="21-50", insurance_amount=5_000_000)
        score, _, _ = _capacity_fit(p)
        assert score == 10  # 4+4+2


class TestProfileCompleteness:
    def test_full_profile(self):
        score, _, _ = _profile_completeness(_test_signup_profile())
        assert score >= 6  # 8/12 fields

    def test_minimal_profile(self):
        score, _, _ = _profile_completeness(_whitby_profile())
        assert score <= 2  # only does_office=true


# ---------------------------------------------------------------------------
# Disqualification rules
# ---------------------------------------------------------------------------

class TestDisqualification:
    def test_rule1_building_mismatch_no_office_escape(self):
        """Industrial-only company + school tender = disqualified."""
        p = CompanyProfile(id="test", does_industrial=True)
        reasons = _check_disqualified({"building_type": "school", "buyer_name": "", "city": ""}, p)
        assert len(reasons) >= 1
        assert any("school" in r for r in reasons)

    def test_rule1_office_escape_hatch(self):
        """does_office=true + government tender = NOT disqualified (escape hatch)."""
        reasons = _check_disqualified(
            {"building_type": "government", "buyer_name": "", "city": ""},
            _whitby_profile()
        )
        assert not any("government" in r and "don't service" in r for r in reasons)

    def test_rule1_full_match(self):
        """does_government=true + government tender = not disqualified."""
        reasons = _check_disqualified(
            {"building_type": "government", "buyer_name": "", "city": ""},
            _test_signup_profile()
        )
        building_dq = [r for r in reasons if "don't service" in r]
        assert len(building_dq) == 0

    def test_rule2_federal_high_value_no_clearance(self):
        p = CompanyProfile(id="test", does_government=True, has_security_clearance=False)
        reasons = _check_disqualified(
            {"building_type": "government", "buyer_name": "Government of Canada",
             "estimated_value": 600_000, "city": ""},
            p
        )
        assert any("security clearance" in r for r in reasons)

    def test_rule3_school_no_vuln_sector(self):
        p = CompanyProfile(id="test", does_school=True, has_vulnerable_sector=False)
        reasons = _check_disqualified(
            {"building_type": "school", "buyer_name": "", "city": ""},
            p
        )
        assert any("vulnerable sector" in r for r in reasons)

    def test_rule4_high_value_no_bond(self):
        p = CompanyProfile(id="test", does_government=True, has_bonded=False)
        reasons = _check_disqualified(
            {"building_type": "government", "buyer_name": "",
             "estimated_value": 1_500_000, "city": ""},
            p
        )
        assert any("bonding" in r for r in reasons)

    def test_rule5_city_outside_areas(self):
        p = _test_signup_profile()
        reasons = _check_disqualified(
            {"building_type": "government", "buyer_name": "", "city": "Thunder Bay"},
            p
        )
        assert any("Thunder Bay" in r for r in reasons)

    def test_rule5_vague_city_no_disqualify(self):
        p = _test_signup_profile()
        reasons = _check_disqualified(
            {"building_type": "government", "buyer_name": "", "city": "Ontario"},
            p
        )
        assert not any("outside" in r for r in reasons)


# ---------------------------------------------------------------------------
# Sanity-check predictions (Gate A)
# ---------------------------------------------------------------------------

class TestSanityCheckPredictions:
    """5 predictions from Gate A, encoded as range assertions."""

    def test_877154_leitrim_strong(self):
        result = score_tender(_leitrim_tender(), _test_signup_profile())
        assert 55 <= result.match_score <= 75, f"Expected strong 55-75, got {result.match_score}"
        assert result.bid_assessment == "strong"
        assert not result.disqualified

    def test_whitby_leitrim_caution_not_disqualified(self):
        """Whitby does_office=true -> escape hatch, NOT disqualified on government."""
        result = score_tender(_leitrim_tender(), _whitby_profile())
        assert result.match_score < 30, f"Expected caution <30, got {result.match_score}"
        assert result.bid_assessment == "caution"
        assert not result.disqualified  # escape hatch: does_office=true

    def test_877154_window_cleaning_strong(self):
        result = score_tender(_window_tender(), _test_signup_profile())
        assert 55 <= result.match_score <= 80, f"Expected strong 55-80, got {result.match_score}"
        assert result.bid_assessment == "strong"
        assert not result.disqualified

    def test_whitby_window_cleaning_caution(self):
        result = score_tender(_window_tender(), _whitby_profile())
        assert result.match_score < 30, f"Expected caution <30, got {result.match_score}"
        assert result.bid_assessment == "caution"
        assert not result.disqualified

    def test_877154_care_strong(self):
        result = score_tender(_care_tender(), _test_signup_profile())
        assert 60 <= result.match_score <= 80, f"Expected strong 60-80, got {result.match_score}"
        assert result.bid_assessment == "strong"
        assert not result.disqualified


# ---------------------------------------------------------------------------
# Score clamping and assessment
# ---------------------------------------------------------------------------

class TestScoreEdgeCases:
    def test_score_capped_at_100(self):
        result = score_tender(
            {"id": "t", "building_type": "government", "buyer_name": "", "city": "Toronto",
             "buyer_type": "federal", "estimated_value": None},
            _test_signup_profile()
        )
        assert 0 <= result.match_score <= 100

    def test_match_reasons_populated(self):
        result = score_tender(_care_tender(), _test_signup_profile())
        assert len(result.match_reasons) >= 1
        assert all(isinstance(r, str) for r in result.match_reasons)

    def test_disqualified_score_zero(self):
        # Industrial-only company + school tender
        p = CompanyProfile(id="test", does_industrial=True, has_vulnerable_sector=False)
        result = score_tender(
            {"id": "t", "building_type": "school", "buyer_name": "", "city": "", "estimated_value": None},
            p
        )
        assert result.disqualified
        assert result.match_score == 0
        assert result.bid_assessment == "caution"
        assert len(result.disqualify_reasons) >= 1

    def test_assessment_thresholds(self):
        """Verify 3-tier thresholds: caution<30, review 30-54, strong>=55."""
        # Use full profile for strong
        result = score_tender(_care_tender(), _test_signup_profile())
        assert result.bid_assessment == "strong"

        # Whitby gives caution
        result2 = score_tender(_care_tender(), _whitby_profile())
        assert result2.bid_assessment == "caution"
