"""
Regression tests for Bonfire JSON API parser.
Validates the payload.projects structure and PascalCase field names
introduced in the Bonfire API (discovered broken since commit 1e96148d, May 3).
"""
import asyncio
import json
from unittest.mock import AsyncMock, patch, MagicMock

import pytest

from scrapers.bonfire_scraper import _scrape_org_api, _parse_bonfire_date, _make_id


# ── Fixtures ────────────────────────────────────────────────────────────

CONFEDERATION_RESPONSE = {
    "success": 1,
    "payload": {
        "projects": {
            "106333": {
                "ProjectID": 106333,
                "ProjectName": "Notice of Planned Procurement - Janitorial Services",
                "ReferenceID": "#26-014",
                "DateClose": "2026-05-12 16:00:00",
                "ProjectStatus": "Open",
                "OrganizationName": "Confederation College",
            },
            "105500": {
                "ProjectID": 105500,
                "ProjectName": "IT Equipment Supply Agreement",
                "ReferenceID": "#26-010",
                "DateClose": "2026-06-01 12:00:00",
                "ProjectStatus": "Open",
                "OrganizationName": "Confederation College",
            },
            "105801": {
                "ProjectID": 105801,
                "ProjectName": "Window Cleaning Services - All Campus Buildings",
                "ReferenceID": "#26-012",
                "DateClose": "2026-05-20 14:00:00",
                "ProjectStatus": "Open",
                "OrganizationName": "Confederation College",
            },
        }
    }
}

EMPTY_RESPONSE = {
    "success": 1,
    "payload": {
        "projects": {}
    }
}

LEGACY_LIST_RESPONSE = {
    "data": [
        {
            "projectName": "Custodial Services Contract",
            "closingDate": "2026-06-15 17:00:00",
            "projectId": "99001",
        },
        {
            "projectName": "Parking Lot Paving",
            "closingDate": "2026-07-01 12:00:00",
            "projectId": "99002",
        },
    ]
}


# ── Helpers ──────────────────────────────────────────────────────────────

def _mock_client(response_data, status_code=200):
    """Create a mock httpx.AsyncClient that returns the given JSON."""
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.json.return_value = response_data

    client = AsyncMock()
    client.get = AsyncMock(return_value=mock_resp)
    return client


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


# ── Tests ────────────────────────────────────────────────────────────────

class TestBonfirePayloadProjects:
    """Test the payload.projects parsing path (the real Bonfire API shape)."""

    def test_extracts_correct_opportunity_count(self):
        """Parser should find all 3 opportunities in the projects dict."""
        client = _mock_client(CONFEDERATION_RESPONSE)
        results, scanned = _run(_scrape_org_api(client, "confederationc", "Confederation College"))
        # 3 opportunities total, but only cleaning ones pass _is_cleaning
        assert scanned == 3

    def test_maps_pascal_case_fields(self):
        """Parser should map ProjectName, DateClose, ProjectID correctly."""
        client = _mock_client(CONFEDERATION_RESPONSE)
        results, scanned = _run(_scrape_org_api(client, "confederationc", "Confederation College"))
        # At least 1 cleaning tender should be found (Janitorial Services)
        assert len(results) >= 1
        janitorial = [r for r in results if "Janitorial" in r["title"]]
        assert len(janitorial) == 1
        t = janitorial[0]
        assert t["title"] == "Notice of Planned Procurement - Janitorial Services"
        assert t["close_date"] == "2026-05-12T20:00:00+00:00"
        assert "106333" in t["source_url"]
        assert t["source"] == "bonfire"
        assert t["buyer_name"] == "Confederation College"

    def test_window_cleaning_also_captured(self):
        """Window Cleaning Services should also pass _is_cleaning."""
        client = _mock_client(CONFEDERATION_RESPONSE)
        results, _ = _run(_scrape_org_api(client, "confederationc", "Confederation College"))
        window = [r for r in results if "Window Cleaning" in r["title"]]
        assert len(window) == 1
        assert window[0]["close_date"] == "2026-05-20T18:00:00+00:00"
        assert "105801" in window[0]["source_url"]

    def test_non_cleaning_filtered_out(self):
        """IT Equipment should NOT pass _is_cleaning."""
        client = _mock_client(CONFEDERATION_RESPONSE)
        results, scanned = _run(_scrape_org_api(client, "confederationc", "Confederation College"))
        it_results = [r for r in results if "IT Equipment" in r["title"]]
        assert len(it_results) == 0
        # But scanned should still be 3
        assert scanned == 3


class TestEmptyPayload:
    """Test handling of empty payload.projects."""

    def test_empty_projects_returns_empty(self):
        client = _mock_client(EMPTY_RESPONSE)
        results, scanned = _run(_scrape_org_api(client, "testorg", "Test Org"))
        assert results == []
        assert scanned == 0

    def test_empty_projects_logs_warning(self):
        client = _mock_client(EMPTY_RESPONSE)
        with patch("scrapers.bonfire_scraper.logger") as mock_logger:
            _run(_scrape_org_api(client, "testorg", "Test Org"))
            mock_logger.warning.assert_called_once()
            assert "0 opportunities" in mock_logger.warning.call_args[0][0]


class TestLegacyListFallback:
    """Test backward compat with {data: [...]} shape (legacy/hypothetical)."""

    def test_legacy_data_list_parsed(self):
        client = _mock_client(LEGACY_LIST_RESPONSE)
        results, scanned = _run(_scrape_org_api(client, "legacyorg", "Legacy Org"))
        # "Custodial Services Contract" should pass _is_cleaning
        assert scanned == 2
        custodial = [r for r in results if "Custodial" in r["title"]]
        assert len(custodial) == 1
        assert custodial[0]["close_date"] == "2026-06-15T21:00:00+00:00"

    def test_legacy_non_cleaning_filtered(self):
        client = _mock_client(LEGACY_LIST_RESPONSE)
        results, _ = _run(_scrape_org_api(client, "legacyorg", "Legacy Org"))
        paving = [r for r in results if "Paving" in r["title"]]
        assert len(paving) == 0


class TestHttpErrors:
    """Test HTTP error handling."""

    def test_non_200_returns_empty(self):
        client = _mock_client({}, status_code=404)
        results, scanned = _run(_scrape_org_api(client, "deadorg", "Dead Org"))
        assert results == []
        assert scanned == 0


class TestDateParser:
    """Test _parse_bonfire_date with various formats.

    Bonfire dates are naive Eastern Time. The parser must localize to
    America/Toronto and convert to UTC. May dates are EDT (UTC-4),
    January dates are EST (UTC-5).
    """

    def test_standard_format_edt(self):
        # May = EDT (UTC-4): 16:00 ET → 20:00 UTC
        assert _parse_bonfire_date("2026-05-12 16:00:00") == "2026-05-12T20:00:00+00:00"

    def test_iso_format_edt(self):
        assert _parse_bonfire_date("2026-05-12T16:00:00") == "2026-05-12T20:00:00+00:00"

    def test_date_only_edt(self):
        # May = EDT: 00:00 ET → 04:00 UTC
        assert _parse_bonfire_date("2026-05-12") == "2026-05-12T04:00:00+00:00"

    def test_standard_format_est(self):
        # January = EST (UTC-5): 16:00 ET → 21:00 UTC
        assert _parse_bonfire_date("2026-01-15 16:00:00") == "2026-01-15T21:00:00+00:00"

    def test_confederation_deadline_exact(self):
        """Regression: Confederation College closes 2026-05-12 16:00 ET = 20:00 UTC."""
        result = _parse_bonfire_date("2026-05-12 16:00:00")
        assert result == "2026-05-12T20:00:00+00:00"

    def test_empty_returns_none(self):
        assert _parse_bonfire_date("") is None
        assert _parse_bonfire_date(None) is None
