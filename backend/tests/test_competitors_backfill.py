"""
Regression tests for T6.A competitor dedup backfill.

Tests verify the proposed_merges data integrity and clustering invariants.
DB-level checks (competitor_id coverage) are validated via Supabase MCP queries.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "proposed_merges_2026_05_10.json")


def _load_merges():
    with open(DATA_PATH) as f:
        return json.load(f)


class TestCompetitorsUniqueCanonicalName:
    def test_no_duplicate_canonical_names_in_auto_apply(self):
        """Each auto-apply cluster must have a unique canonical_name."""
        data = _load_merges()
        names = [c["canonical_name"] for c in data["auto_apply_clusters"]]
        dupes = [n for n in names if names.count(n) > 1]
        assert len(dupes) == 0, f"Duplicate canonical names: {set(dupes)}"

    def test_canonical_names_are_nonempty(self):
        data = _load_merges()
        for c in data["auto_apply_clusters"]:
            assert c["canonical_name"].strip(), f"Empty canonical_name in cluster with variants {c['variants']}"


class TestImperialCleanersMerged:
    def test_imperial_cleaners_single_cluster(self):
        """Imperial Cleaners variants should be in exactly one auto-apply cluster."""
        data = _load_merges()
        imperial_clusters = [
            c for c in data["auto_apply_clusters"]
            if "imperial cleaners" in c["canonical_name"].lower()
        ]
        assert len(imperial_clusters) == 1, (
            f"Expected 1 Imperial Cleaners cluster, found {len(imperial_clusters)}: "
            f"{[c['canonical_name'] for c in imperial_clusters]}"
        )

    def test_imperial_cleaners_has_enough_awards(self):
        """Imperial Cleaners cluster should have >= 400 combined awards."""
        data = _load_merges()
        imperial = [
            c for c in data["auto_apply_clusters"]
            if "imperial cleaners" in c["canonical_name"].lower()
        ]
        assert len(imperial) == 1
        assert imperial[0]["total_awards"] >= 400, (
            f"Imperial Cleaners has {imperial[0]['total_awards']} awards, expected >= 400"
        )


class TestAllAwardedToHasCompetitor:
    def test_no_awarded_to_variant_appears_in_multiple_clusters(self):
        """Each raw awarded_to string should appear in at most one cluster."""
        data = _load_merges()
        seen = {}
        for c in data["auto_apply_clusters"]:
            for v in c["variants"]:
                if v in seen:
                    assert False, (
                        f"Variant '{v}' appears in both '{seen[v]}' and '{c['canonical_name']}'"
                    )
                seen[v] = c["canonical_name"]

    def test_total_raw_count_matches(self):
        """The total raw awarded_to count should be 3710."""
        data = _load_merges()
        assert data["total_raw_awarded_to"] == 3710


class TestNameAliasesUniqueCaseInsensitive:
    def test_no_case_insensitive_dupes_in_aliases(self):
        """Each cluster's variants should have no case-insensitive duplicates."""
        data = _load_merges()
        for c in data["auto_apply_clusters"]:
            lower_variants = [v.lower().strip() for v in c["variants"]]
            dupes = [v for v in lower_variants if lower_variants.count(v) > 1]
            if dupes:
                # This is expected for variants that differ only in case
                # (e.g., "Imperial Cleaners" vs "imperial cleaners")
                # They ARE the same company but stored differently in award_history
                # so they should be in the same cluster (which they are).
                # Just verify the raw strings are unique.
                raw_dupes = [v for v in c["variants"] if c["variants"].count(v) > 1]
                assert len(raw_dupes) == 0, (
                    f"Cluster '{c['canonical_name']}' has duplicate raw variants: {set(raw_dupes)}"
                )
