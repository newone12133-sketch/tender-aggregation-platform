"""Tests for award intelligence service helpers."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.award_intelligence import (
    decode_solicitation_procedure,
    is_merx_award,
    compute_winner_stats,
)


class TestDecodeSolicitationProcedure:
    def test_known_codes(self):
        assert decode_solicitation_procedure("OB") == "Competitive — Open Bidding"
        assert decode_solicitation_procedure("TC") == "Competitive — Traditional"
        assert decode_solicitation_procedure("TN") == "Non-competitive"
        assert decode_solicitation_procedure("AC") == "Advance Contract Award Notice"
        assert decode_solicitation_procedure("ST") == "Competitive — Selective Tendering"

    def test_case_insensitive(self):
        assert decode_solicitation_procedure("ob") == "Competitive — Open Bidding"
        assert decode_solicitation_procedure("tc") == "Competitive — Traditional"

    def test_with_whitespace(self):
        assert decode_solicitation_procedure("  OB  ") == "Competitive — Open Bidding"

    def test_unknown_code(self):
        assert decode_solicitation_procedure("ZZ") is None

    def test_none_input(self):
        assert decode_solicitation_procedure(None) is None

    def test_empty_string(self):
        assert decode_solicitation_procedure("") is None


class TestIsMerxAward:
    def test_numeric_id_is_merx(self):
        assert is_merx_award("123456") is True

    def test_merx_prefixed(self):
        assert is_merx_award("merx_12345") is True
        assert is_merx_award("merx-67890") is True

    def test_federal_hash_not_merx(self):
        # 32-char md5 hex from federal_proactive import
        assert is_merx_award("4c15cb37c77054cb9fb29fd3ed3f9c5f") is False

    def test_tobids_not_merx(self):
        assert is_merx_award("tobids_abc123") is False

    def test_none_input(self):
        assert is_merx_award(None) is False

    def test_empty_string(self):
        assert is_merx_award("") is False


class TestComputeWinnerStats:
    def test_basic_counting(self):
        awards = [
            {"awarded_to": "CleanCo Inc.", "city": "Toronto"},
            {"awarded_to": "CleanCo Inc.", "city": "Mississauga"},
            {"awarded_to": "Other Corp", "city": "Ottawa"},
            {"awarded_to": "CleanCo Inc.", "city": "Toronto"},
        ]
        stats = compute_winner_stats("CleanCo Inc.", awards)
        assert stats["prior_wins"] == 3
        assert set(stats["regions"]) == {"Toronto", "Mississauga"}

    def test_case_insensitive(self):
        awards = [
            {"awarded_to": "ACME Cleaning", "city": "Hamilton"},
            {"awarded_to": "acme cleaning", "city": "London"},
        ]
        stats = compute_winner_stats("Acme Cleaning", awards)
        assert stats["prior_wins"] == 2

    def test_no_matches(self):
        awards = [{"awarded_to": "Other Corp", "city": "Ottawa"}]
        stats = compute_winner_stats("Nobody Inc.", awards)
        assert stats["prior_wins"] == 0
        assert stats["regions"] == []

    def test_empty_awarded_to(self):
        stats = compute_winner_stats("", [{"awarded_to": "", "city": "X"}])
        assert stats["prior_wins"] == 0

    def test_none_awarded_to(self):
        stats = compute_winner_stats(None, [])
        assert stats["prior_wins"] == 0
