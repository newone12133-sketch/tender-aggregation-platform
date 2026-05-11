"""Tests for ["*"] wildcard sentinel and service_areas scoring/disqualification."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.match_scoring import (
    CompanyProfile, score_tender,
    _service_area_fit, _check_disqualified,
)


def _company(**kwargs):
    defaults = dict(id="test-sentinel", city="Toronto", service_areas=[])
    defaults.update(kwargs)
    return CompanyProfile(**defaults)


def _tender(**kwargs):
    defaults = dict(id="tender-1", city="Sudbury", building_type="office")
    defaults.update(kwargs)
    return defaults


def test_wildcard_scores_high():
    """["*"] sentinel should score 20 (max for service area dimension)."""
    company = _company(service_areas=["*"])
    score, reasons, notes = _service_area_fit(_tender(city="Sudbury"), company)
    assert score == 20
    assert any("all of Ontario" in r for r in reasons)


def test_wildcard_not_disqualified():
    """["*"] sentinel should never trigger city-mismatch disqualification."""
    company = _company(service_areas=["*"], does_office=True)
    reasons = _check_disqualified(_tender(city="Sudbury"), company)
    city_reasons = [r for r in reasons if "outside your service areas" in r]
    assert len(city_reasons) == 0


def test_specific_city_mismatch_disqualified():
    """Company with specific cities should be disqualified for out-of-area tenders."""
    company = _company(service_areas=["Toronto"], does_office=True)
    reasons = _check_disqualified(_tender(city="Sudbury"), company)
    assert any("outside your service areas" in r for r in reasons)


def test_empty_array_neutral():
    """Empty service_areas should give neutral score (5) and NOT disqualify."""
    company = _company(service_areas=[])
    score, reasons, notes = _service_area_fit(_tender(city="Sudbury"), company)
    assert score == 5
    dq_reasons = _check_disqualified(_tender(city="Sudbury"), company)
    city_reasons = [r for r in dq_reasons if "outside your service areas" in r]
    assert len(city_reasons) == 0
