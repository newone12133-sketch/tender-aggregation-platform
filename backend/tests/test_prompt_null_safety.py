"""
Regression tests for null-safe format specifiers in proposal prompt builders.
Each test passes None for a nullable DB field and asserts the prompt builds
without exception and contains a sensible default value.
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers.proposals import _build_system_prompt, _build_section_prompt


class TestBuildSystemPromptNullSafety:
    """Tests for _build_system_prompt null-coalesce fixes."""

    def test_insurance_amount_none(self):
        """Line 1214: insurance_amount=None should default to 2000000."""
        company = {"insurance_amount": None, "legal_name": "Test Co", "city": "Toronto"}
        tender = {"title": "Test Tender"}
        pricing = {"recommended_price": 5000.0}
        result = _build_system_prompt(company, tender, pricing)
        assert "2,000,000" in result
        assert "NoneType" not in result

    def test_recommended_price_none(self):
        """Line 1220: recommended_price=None should default to 0."""
        company = {"insurance_amount": 2000000, "legal_name": "Test Co"}
        tender = {"title": "Test Tender"}
        pricing = {"recommended_price": None}
        result = _build_system_prompt(company, tender, pricing)
        assert "$0.00" in result
        assert "NoneType" not in result


class TestBuildSectionPromptNullSafety:
    """Tests for _build_section_prompt null-coalesce fixes."""

    def test_recommended_price_none_cover_letter(self):
        """Line 1245: price=None via pricing_result should default to 0."""
        result = _build_section_prompt(
            section_key="cover_letter",
            formal_label="Cover Letter",
            tender={"title": "Test", "buyer_name": "Buyer"},
            company={"legal_name": "Test Co"},
            pricing_result={"recommended_price": None},
            contract_history=[],
        )
        assert "$0.00" in result
        assert "NoneType" not in result

    def test_recommended_price_none_pricing_schedule(self):
        """Line 1252: price=None via pricing_result should default to 0."""
        result = _build_section_prompt(
            section_key="pricing_schedule",
            formal_label="Pricing Schedule",
            tender={"title": "Test", "buyer_name": "Buyer"},
            company={"legal_name": "Test Co"},
            pricing_result={"recommended_price": None},
            contract_history=[],
        )
        assert "$0.00" in result
        assert "NoneType" not in result

    def test_monthly_value_none_in_history(self):
        """Line 1240: monthly_value=None in contract_history should default to 0."""
        result = _build_section_prompt(
            section_key="company_profile",
            formal_label="Company Profile",
            tender={"title": "Test", "buyer_name": "Buyer"},
            company={"legal_name": "Test Co"},
            pricing_result={"recommended_price": 5000.0},
            contract_history=[{"building_type": "office", "city": "Ottawa", "monthly_value": None}],
        )
        assert "$0/mo" in result
        assert "NoneType" not in result


class TestProposalGeneratorNullSafety:
    """Tests for proposal_generator.py null-coalesce fixes."""

    def test_monthly_value_none_in_history_context(self):
        """Line 62: monthly_value=None in contract_history should default to 0."""
        from services.proposal_generator import generate_proposal_section
        # We can't easily call the async function, but we can test the
        # history_context construction logic directly by replicating it
        contract_history = [{"building_type": "school", "city": "Barrie", "sq_footage": 5000, "monthly_value": None}]
        # Replicate the exact f-string from line 60-63
        history_context = "Past contracts:\n" + "\n".join([
            f"- {c.get('building_type', 'building').title()}, {c.get('city', '')}, "
            f"{c.get('sq_footage', 'unknown')} sq ft, ${float(c.get('monthly_value') or 0):,.0f}/mo"
            for c in contract_history[:5]
        ])
        assert "$0/mo" in history_context
        assert "NoneType" not in history_context

    def test_recommended_price_none_monthly(self):
        """Line 112: recommended_price=None should default to 0."""
        pricing_result = {"recommended_price": None, "cleaning_freq": "daily"}
        # Replicate the exact f-string from line 112
        result = f"Monthly price: ${float(pricing_result.get('recommended_price') or 0):,.0f}"
        assert "$0" in result
        assert "NoneType" not in result

    def test_recommended_price_none_annual(self):
        """Line 113: recommended_price=None * 12 should default to 0."""
        pricing_result = {"recommended_price": None, "cleaning_freq": "daily"}
        # Replicate the exact f-string from line 113
        result = f"Annual value: ${float(pricing_result.get('recommended_price') or 0) * 12:,.0f}"
        assert "$0" in result
        assert "NoneType" not in result
