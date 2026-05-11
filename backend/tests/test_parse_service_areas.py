"""Tests for parse_service_areas() — all input shapes."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.match_scoring import parse_service_areas


def test_array_passthrough():
    assert parse_service_areas(["Toronto", "Ottawa"]) == ["Toronto", "Ottawa"]


def test_dict_all_subkeys():
    """Dict with all 4 location subkeys should extract and dedupe all."""
    result = parse_service_areas({
        "regions": ["Durham"],
        "counties": ["Bruce"],
        "districts": ["Algoma"],
        "single_tier": ["Toronto"],
    })
    assert "Durham" in result
    assert "Bruce" in result
    assert "Algoma" in result
    assert "Toronto" in result
    assert len(result) == 4


def test_dict_partial_subkeys():
    """Dict with only some subkeys should extract what's present."""
    result = parse_service_areas({"regions": ["Durham"]})
    assert result == ["Durham"]


def test_dict_with_source_stripped():
    """The 'source' metadata key should be ignored."""
    result = parse_service_areas({"source": "oecm_scraper", "single_tier": ["Hamilton"]})
    assert result == ["Hamilton"]
    assert "oecm_scraper" not in result


def test_dict_dedupe():
    """Duplicate city across subkeys should appear only once."""
    result = parse_service_areas({
        "regions": ["Toronto"],
        "single_tier": ["Toronto"],
    })
    assert result == ["Toronto"]


def test_empty_inputs():
    assert parse_service_areas(None) == []
    assert parse_service_areas([]) == []
    assert parse_service_areas({}) == []
