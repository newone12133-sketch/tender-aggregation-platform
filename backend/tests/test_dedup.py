"""Unit tests for cross-source tender dedup logic (Session 2.5).

Tests normalize_title, GENERIC_TITLES guard, and match_existing_tender logic
including cross-source matching, same-source negative case, date-discriminator
negative case, and generic-title guard.
"""
import os
import sys

os.environ.setdefault("ANTHROPIC_API_KEY", "test-dummy")
os.environ.setdefault("SUPABASE_URL", "https://test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test-dummy")
os.environ.setdefault("CLERK_FRONTEND_API_URL", "https://test.clerk.dev")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest
from dedup import normalize_title, match_existing_tender, merge_into_canonical, GENERIC_TITLES


# ---------------------------------------------------------------------------
# Mock Supabase client
# ---------------------------------------------------------------------------

class _MockExecute:
    def __init__(self, data):
        self.data = data


class _MockQuery:
    """Chainable mock that mimics supabase.table().select().eq().gte().lt().execute()."""
    def __init__(self, rows):
        self._rows = rows

    def select(self, *a, **kw):
        return self

    def eq(self, col, val):
        self._rows = [r for r in self._rows if r.get(col) == val]
        return self

    def gte(self, col, val):
        self._rows = [r for r in self._rows if (r.get(col) or "") >= val]
        return self

    def lt(self, col, val):
        self._rows = [r for r in self._rows if (r.get(col) or "") < val]
        return self

    def execute(self):
        return _MockExecute(self._rows)


class _MockTable:
    def __init__(self, rows):
        self._rows = rows
        self.last_update = None

    def select(self, *a, **kw):
        return _MockQuery(self._rows)

    def update(self, data):
        self.last_update = data
        return self

    def eq(self, col, val):
        return self

    def execute(self):
        return _MockExecute([])


class MockSupabase:
    def __init__(self, tender_rows):
        self._tender_rows = tender_rows
        self._table_obj = _MockTable(tender_rows)

    def table(self, name):
        if name == "tenders":
            return self._table_obj
        return _MockTable([])


CARE_ROW = {
    "id": "9f28dc9b-7850-4368-b6e8-05c92fbb1821",
    "source": "canadabuys",
    "external_id": "4c15cb37c77054cb9fb29fd3ed3f9c5f",
    "title": "Centre for Atmospheric Research Experiments (CARE) Janitorial Contract",
    "is_active": True,
    "close_date": "2026-05-14T14:00:00+00:00",
    "source_url": None,
    "buyer_type": None,
    "region": "Ontario",
}


# ---------------------------------------------------------------------------
# normalize_title tests
# ---------------------------------------------------------------------------

class TestNormalizeTitle:
    def test_lowercases(self):
        assert normalize_title("Janitorial CONTRACT") == "janitorial contract"

    def test_strips_outer_whitespace(self):
        assert normalize_title("  Janitorial  ") == "janitorial"

    def test_collapses_internal_whitespace(self):
        assert normalize_title("Janitorial    Contract") == "janitorial contract"

    def test_trailing_space_caught(self):
        # The CFHA Borden case — single trailing space caused missed match
        assert normalize_title("CFHA - Janitorial Services HSC Borden ") == \
               normalize_title("CFHA - Janitorial Services HSC Borden")

    def test_handles_none(self):
        assert normalize_title(None) == ""

    def test_handles_empty(self):
        assert normalize_title("") == ""

    def test_tabs_and_newlines(self):
        assert normalize_title("Janitorial\t\nContract") == "janitorial contract"


# ---------------------------------------------------------------------------
# GENERIC_TITLES guard tests
# ---------------------------------------------------------------------------

class TestGenericTitles:
    def test_known_generics_in_set(self):
        for t in [
            "contracted building cleaning",
            "cleaning and maintenance, janitorial",
            "custodial services",
            "laundry and dry cleaning services",
        ]:
            assert t in GENERIC_TITLES, f"{t} should be in GENERIC_TITLES"

    def test_specific_titles_not_in_set(self):
        for t in [
            normalize_title("Centre for Atmospheric Research Experiments (CARE) Janitorial Contract"),
            normalize_title("CFHA - Janitorial Services HSC Borden"),
            normalize_title("EJ196-260830 Janitorial Cleaning Services Canadian Forces Station Leitrim"),
            normalize_title("Window Cleaning Services for Various Buildings"),
        ]:
            assert t not in GENERIC_TITLES, f"{t} should NOT be in GENERIC_TITLES"


# ---------------------------------------------------------------------------
# match_existing_tender tests
# ---------------------------------------------------------------------------

class TestMatchExisting:
    def test_returns_none_for_no_data(self):
        mock = MockSupabase([])
        result = match_existing_tender(mock, "Some Title", "2026-06-01T00:00:00", "merx", "merx-123")
        assert result is None

    def test_returns_existing_for_cross_source_match(self):
        mock = MockSupabase([CARE_ROW])
        result = match_existing_tender(
            mock,
            "Centre for Atmospheric Research Experiments (CARE) Janitorial Contract",
            "2026-05-14T14:00:00",
            "merx",
            "merx-872138cc99a93116",
        )
        assert result is not None
        assert result["source"] == "canadabuys"

    def test_returns_none_for_same_source_same_external_id(self):
        mock = MockSupabase([CARE_ROW])
        result = match_existing_tender(
            mock,
            "Centre for Atmospheric Research Experiments (CARE) Janitorial Contract",
            "2026-05-14T14:00:00",
            "canadabuys",
            "4c15cb37c77054cb9fb29fd3ed3f9c5f",
        )
        assert result is None

    def test_returns_none_for_generic_title(self):
        generic_row = {**CARE_ROW, "title": "Contracted building cleaning"}
        mock = MockSupabase([generic_row])
        result = match_existing_tender(
            mock,
            "Contracted building cleaning",
            "2026-05-14T00:00:00",
            "canadabuys_federal",
            "cb-fed-new-123",
        )
        assert result is None

    def test_returns_none_for_different_close_date(self):
        mock = MockSupabase([CARE_ROW])
        result = match_existing_tender(
            mock,
            "Centre for Atmospheric Research Experiments (CARE) Janitorial Contract",
            "2027-12-31T00:00:00",
            "merx",
            "merx-different-rfp",
        )
        assert result is None

    def test_returns_none_for_no_title(self):
        mock = MockSupabase([CARE_ROW])
        assert match_existing_tender(mock, "", "2026-05-14T00:00:00", "merx", "m1") is None
        assert match_existing_tender(mock, None, "2026-05-14T00:00:00", "merx", "m1") is None

    def test_returns_none_for_no_close_date(self):
        mock = MockSupabase([CARE_ROW])
        assert match_existing_tender(mock, "Some Title", None, "merx", "m1") is None

    def test_case_insensitive_match(self):
        mock = MockSupabase([CARE_ROW])
        result = match_existing_tender(
            mock,
            "CENTRE FOR ATMOSPHERIC RESEARCH EXPERIMENTS (CARE) JANITORIAL CONTRACT",
            "2026-05-14T14:00:00",
            "merx",
            "merx-new",
        )
        assert result is not None


# ---------------------------------------------------------------------------
# merge_into_canonical tests
# ---------------------------------------------------------------------------

class TestMergeIntoCanonical:
    def test_fills_null_fields(self):
        mock = MockSupabase([])
        canonical = {"id": "abc", "source": "canadabuys", "external_id": "cb-1", "source_url": None, "region": "Ontario"}
        incoming = {"source": "merx", "external_id": "m-1", "source_url": "https://merx.com/123", "region": "Ontario"}
        updates = merge_into_canonical(mock, "abc", canonical, incoming)
        assert "source_url" in updates
        assert updates["source_url"] == "https://merx.com/123"

    def test_does_not_overwrite_existing(self):
        mock = MockSupabase([])
        canonical = {"id": "abc", "source": "canadabuys", "external_id": "cb-1", "source_url": "https://existing.com", "region": "Ontario"}
        incoming = {"source": "merx", "external_id": "m-1", "source_url": "https://merx.com/123", "region": "Quebec"}
        updates = merge_into_canonical(mock, "abc", canonical, incoming)
        assert updates.get("source_url") is None or "source_url" not in updates or updates.get("source_url") != "https://merx.com/123"
        # source_url should NOT be in updates since canonical already has one
        assert "source_url" not in updates
