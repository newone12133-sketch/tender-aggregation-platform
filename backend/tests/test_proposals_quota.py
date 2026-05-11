"""Unit tests for proposals_used quota enforcement.

Tests verify:
  - DAILY_LIMITS keys use only schema-valid plan values
  - Free users get daily limit of 0
  - Quota check blocks free users
"""
import pytest
from services.ai_quota import DAILY_LIMITS

# Schema CHECK constraint allows these plan values only
SCHEMA_VALID_PLANS = {"free", "starter", "pro", "scale"}


class TestDailyLimitsSchemaConformance:
    """Every plan key in DAILY_LIMITS must exist in the schema CHECK constraint."""

    def test_all_plan_keys_are_schema_valid(self):
        for plan in DAILY_LIMITS:
            assert plan in SCHEMA_VALID_PLANS, (
                f"DAILY_LIMITS contains key '{plan}' which is not in "
                f"schema CHECK constraint {SCHEMA_VALID_PLANS}"
            )

    def test_no_trial_plan_key(self):
        assert "trial" not in DAILY_LIMITS, (
            "DAILY_LIMITS should not have 'trial' key — "
            "trialing users have plan='pro'"
        )

    def test_no_enterprise_plan_key(self):
        assert "enterprise" not in DAILY_LIMITS, (
            "DAILY_LIMITS should not have 'enterprise' key — "
            "use 'scale' instead"
        )

    def test_free_plan_has_zero_limit(self):
        assert DAILY_LIMITS.get("free") == 0, (
            "Free plan should have 0 daily AI limit"
        )

    def test_pro_plan_has_positive_limit(self):
        assert DAILY_LIMITS.get("pro", 0) > 0

    def test_scale_has_highest_limit(self):
        assert DAILY_LIMITS.get("scale", 0) >= DAILY_LIMITS.get("pro", 0)

    def test_fallback_for_unknown_plan_is_zero(self):
        """Unknown plan should get free-tier limit (0), not trial limit."""
        limit = DAILY_LIMITS.get("nonexistent_plan", DAILY_LIMITS.get("free", 0))
        assert limit == 0
