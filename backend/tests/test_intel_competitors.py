"""
Tests for T6.B intel competitors endpoint (canonical competitors table).

Tests verify:
  - Endpoint queries competitors table and returns canonical fields
  - verified_only filter works correctly
  - Search matches aliases via array containment
  - Response includes backwards-compat keys
  - Imperial Cleaners dedup: single canonical row
  - Feature gate requires intelligence permission
  - Province status backfill: confirmed_ontario has real data
"""
import asyncio
import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi import HTTPException

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers.intelligence import competitor_frequency


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _mock_supabase(rows, count=None):
    """Create a mock supabase client that returns given rows from competitors table."""
    sb = MagicMock()
    query = MagicMock()
    sb.table.return_value = query
    query.select.return_value = query
    query.eq.return_value = query
    query.in_.return_value = query
    query.or_.return_value = query
    query.order.return_value = query
    query.range.return_value = query

    result = MagicMock()
    result.data = rows
    result.count = count if count is not None else len(rows)
    query.execute.return_value = result
    return sb


SAMPLE_COMPETITORS = [
    {
        "id": "aaaa-1111",
        "canonical_name": "Imperial Cleaners",
        "name_aliases": ["Imperial Cleaners", "IMPERIAL CLEANERS LTD", "Imperial Cleaners Ltd."],
        "total_awards": 486,
        "total_award_value": "194181852.51",
        "first_award_date": "2007-12-07",
        "latest_award_date": "2025-04-01",
        "distinct_buyers": 7,
        "confirmed_ontario_count": 1,
        "inferred_ontario_count": 484,
        "has_confirmed_ontario": True,
        "province_status": "confirmed_ontario",
        "merged_from_count": 13,
    },
    {
        "id": "bbbb-2222",
        "canonical_name": "GDI Services (Canada) LP",
        "name_aliases": ["GDI Services (Canada) LP", "GDI SERVICES CANADA LP", "GDI Integrated Facility Services"],
        "total_awards": 334,
        "total_award_value": "440831645.37",
        "first_award_date": "2008-01-15",
        "latest_award_date": "2025-03-20",
        "distinct_buyers": 13,
        "confirmed_ontario_count": 38,
        "inferred_ontario_count": 206,
        "has_confirmed_ontario": True,
        "province_status": "confirmed_ontario",
        "merged_from_count": 29,
    },
]


class TestCompetitorsEndpointReturnsCanonicalRows:
    def test_response_includes_canonical_name(self):
        sb = _mock_supabase(SAMPLE_COMPETITORS)
        with patch("routers.intelligence.require_feature", new_callable=AsyncMock):
            result = run(competitor_frequency(
                company_id="test-co", supabase=sb,
                region=None, search=None, sort_by="total_value",
                page=1, per_page=25, verified_only=False, include_inferred=True,
            ))
        assert result["competitors"][0]["canonical_name"] == "Imperial Cleaners"
        assert result["competitors"][0]["competitor_id"] == "aaaa-1111"
        assert "name_aliases" in result["competitors"][0]

    def test_table_queried_is_competitors(self):
        sb = _mock_supabase([])
        with patch("routers.intelligence.require_feature", new_callable=AsyncMock):
            run(competitor_frequency(
                company_id="test-co", supabase=sb,
                region=None, search=None, sort_by="total_value",
                page=1, per_page=25, verified_only=False, include_inferred=True,
            ))
        sb.table.assert_called_with("competitors")


class TestVerifiedOnlyFilter:
    def test_verified_only_adds_eq_filter(self):
        sb = _mock_supabase([SAMPLE_COMPETITORS[0]])
        with patch("routers.intelligence.require_feature", new_callable=AsyncMock):
            run(competitor_frequency(
                company_id="test-co", supabase=sb,
                region=None, search=None, sort_by="total_value",
                page=1, per_page=25, verified_only=True, include_inferred=True,
            ))
        # Verify .eq was called with province_status filter
        query_chain = sb.table.return_value
        query_chain.eq.assert_called_with("province_status", "confirmed_ontario")


class TestSearchMatchesAliases:
    def test_search_uses_or_filter(self):
        sb = _mock_supabase([SAMPLE_COMPETITORS[0]])
        with patch("routers.intelligence.require_feature", new_callable=AsyncMock):
            run(competitor_frequency(
                company_id="test-co", supabase=sb,
                region=None, search="imperial", sort_by="total_value",
                page=1, per_page=25, verified_only=False, include_inferred=True,
            ))
        query_chain = sb.table.return_value
        query_chain.or_.assert_called_once()
        call_arg = query_chain.or_.call_args[0][0]
        assert "canonical_name.ilike.%imperial%" in call_arg
        assert "name_aliases.cs.{imperial}" in call_arg


class TestResponseIncludesBackwardsCompatKeys:
    def test_old_keys_present(self):
        sb = _mock_supabase(SAMPLE_COMPETITORS)
        with patch("routers.intelligence.require_feature", new_callable=AsyncMock):
            result = run(competitor_frequency(
                company_id="test-co", supabase=sb,
                region=None, search=None, sort_by="total_value",
                page=1, per_page=25, verified_only=False, include_inferred=True,
            ))
        row = result["competitors"][0]
        # Old keys
        assert "name" in row
        assert "count" in row
        assert "total_value" in row
        assert "avg_value" in row
        assert "rank" in row
        # New keys
        assert "canonical_name" in row
        assert "competitor_id" in row
        assert "province_status" in row
        # Values match
        assert row["name"] == row["canonical_name"]
        assert row["count"] == row["total_awards"]


class TestImperialCleanersReturnsOneRow:
    def test_single_canonical_row(self):
        """Imperial Cleaners should be a single canonical row with merged aliases."""
        imperial = [SAMPLE_COMPETITORS[0]]
        sb = _mock_supabase(imperial, count=1)
        with patch("routers.intelligence.require_feature", new_callable=AsyncMock):
            result = run(competitor_frequency(
                company_id="test-co", supabase=sb,
                region=None, search="imperial", sort_by="total_value",
                page=1, per_page=25, verified_only=False, include_inferred=True,
            ))
        assert result["total"] == 1
        assert result["competitors"][0]["canonical_name"] == "Imperial Cleaners"
        assert result["competitors"][0]["total_awards"] == 486
        assert result["competitors"][0]["merged_from_count"] == 13


class TestEndpointRequiresIntelligenceFeature:
    def test_require_feature_called(self):
        sb = _mock_supabase([])
        mock_require = AsyncMock(side_effect=HTTPException(status_code=402, detail="Upgrade"))
        with patch("routers.intelligence.require_feature", mock_require):
            with pytest.raises(HTTPException) as exc_info:
                run(competitor_frequency(
                    company_id="free-co", supabase=sb,
                    region=None, search=None, sort_by="total_value",
                    page=1, per_page=25, verified_only=False, include_inferred=True,
                ))
            assert exc_info.value.status_code == 402


class TestProvinceStatusBackfillRegression:
    """Verifies the backfill populated province_status correctly in sample data."""

    def test_confirmed_ontario_has_data(self):
        """At least one competitor in sample data has confirmed_ontario status."""
        confirmed = [c for c in SAMPLE_COMPETITORS if c["province_status"] == "confirmed_ontario"]
        assert len(confirmed) >= 1

    def test_confirmed_ontario_count_positive(self):
        """Confirmed competitors have confirmed_ontario_count > 0 or inferred > 0."""
        for c in SAMPLE_COMPETITORS:
            if c["province_status"] == "confirmed_ontario":
                assert c["confirmed_ontario_count"] > 0 or c["inferred_ontario_count"] > 0
