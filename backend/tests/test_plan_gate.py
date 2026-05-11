"""Unit tests for plan_gate.py — feature gating by subscription tier.

Tests verify:
  - FEATURE_TIERS keys use only schema-valid plan values
  - effective_plan() returns correct plan for every status
  - is_trial_expired() detects expired trials in real-time
  - require_feature() raises 402 for Free users, allows Pro users
"""
import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from fastapi import HTTPException

from services.plan_gate import (
    FEATURE_TIERS, effective_plan, is_trial_expired, require_feature,
)

def run(coro):
    """Run an async function synchronously for tests."""
    return asyncio.get_event_loop().run_until_complete(coro)

# Schema CHECK constraint allows these plan values only
SCHEMA_VALID_PLANS = {"free", "starter", "pro", "scale"}


class TestFeatureTiersSchemaConformance:
    """Every plan value in FEATURE_TIERS must exist in the schema CHECK constraint."""

    def test_all_plan_values_are_schema_valid(self):
        for feature, plans in FEATURE_TIERS.items():
            for plan in plans:
                assert plan in SCHEMA_VALID_PLANS, (
                    f"FEATURE_TIERS['{feature}'] contains '{plan}' which is not in "
                    f"schema CHECK constraint {SCHEMA_VALID_PLANS}"
                )

    def test_no_trial_plan_value(self):
        """'trial' is a status, not a plan — should not appear in FEATURE_TIERS."""
        for feature, plans in FEATURE_TIERS.items():
            assert "trial" not in plans, (
                f"FEATURE_TIERS['{feature}'] contains 'trial' — "
                "trialing users have plan='pro', not plan='trial'"
            )

    def test_no_enterprise_plan_value(self):
        """'enterprise' was renamed to 'scale'."""
        for feature, plans in FEATURE_TIERS.items():
            assert "enterprise" not in plans, (
                f"FEATURE_TIERS['{feature}'] contains 'enterprise' — "
                "use 'scale' instead"
            )


class TestEffectivePlan:
    def test_pro_trialing_returns_pro(self):
        sub = {"plan": "pro", "status": "trialing",
               "trial_ends_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()}
        assert effective_plan(sub) == "pro"

    def test_pro_active_returns_pro(self):
        assert effective_plan({"plan": "pro", "status": "active"}) == "pro"

    def test_pro_canceled_returns_free(self):
        assert effective_plan({"plan": "pro", "status": "canceled"}) == "free"

    def test_pro_past_due_returns_free(self):
        assert effective_plan({"plan": "pro", "status": "past_due"}) == "free"

    def test_pro_unpaid_returns_free(self):
        assert effective_plan({"plan": "pro", "status": "unpaid"}) == "free"

    def test_pro_incomplete_expired_returns_free(self):
        assert effective_plan({"plan": "pro", "status": "incomplete_expired"}) == "free"

    def test_pro_trial_expired_returns_free(self):
        assert effective_plan({"plan": "pro", "status": "trial_expired"}) == "free"

    def test_free_canceled_returns_free(self):
        assert effective_plan({"plan": "free", "status": "canceled"}) == "free"

    def test_scale_active_returns_scale(self):
        assert effective_plan({"plan": "scale", "status": "active"}) == "scale"

    def test_missing_plan_defaults_free(self):
        assert effective_plan({"status": "active"}) == "free"

    def test_missing_status_defaults_free(self):
        """Missing status treated as 'canceled' → free."""
        assert effective_plan({"plan": "pro"}) == "free"

    def test_expired_trial_realtime_returns_free(self):
        """Trial with trial_ends_at in the past should return free immediately,
        even if the nightly cron hasn't run yet."""
        sub = {"plan": "pro", "status": "trialing",
               "trial_ends_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
        assert effective_plan(sub) == "free"

    def test_active_trial_not_expired(self):
        sub = {"plan": "pro", "status": "trialing",
               "trial_ends_at": (datetime.now(timezone.utc) + timedelta(days=14)).isoformat()}
        assert effective_plan(sub) == "pro"


class TestIsTrialExpired:
    def test_trialing_past_date_is_expired(self):
        sub = {"status": "trialing",
               "trial_ends_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
        assert is_trial_expired(sub) is True

    def test_trialing_future_date_is_not_expired(self):
        sub = {"status": "trialing",
               "trial_ends_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()}
        assert is_trial_expired(sub) is False

    def test_active_status_is_never_trial_expired(self):
        sub = {"status": "active",
               "trial_ends_at": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()}
        assert is_trial_expired(sub) is False

    def test_no_trial_ends_at_is_not_expired(self):
        assert is_trial_expired({"status": "trialing"}) is False

    def test_z_suffix_handled(self):
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert is_trial_expired({"status": "trialing", "trial_ends_at": past}) is True


def _mock_supabase(sub_data):
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value = MagicMock(data=sub_data)
    return sb

FREE_SUB = {"plan": "free", "status": "canceled", "trial_ends_at": None}


class TestRequireFeature:
    def test_free_user_gets_402_on_ai_proposal(self):
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "ai_proposal", _mock_supabase(FREE_SUB)))
        assert exc.value.status_code == 402

    def test_free_user_gets_402_on_rfp_reader(self):
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "rfp_reader", _mock_supabase(FREE_SUB)))
        assert exc.value.status_code == 402

    def test_free_user_gets_402_on_document_vault(self):
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "document_vault", _mock_supabase(FREE_SUB)))
        assert exc.value.status_code == 402

    def test_free_user_gets_402_on_intelligence(self):
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "intelligence", _mock_supabase(FREE_SUB)))
        assert exc.value.status_code == 402

    def test_free_user_gets_402_on_outreach(self):
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "outreach", _mock_supabase(FREE_SUB)))
        assert exc.value.status_code == 402

    def test_pro_trialing_allowed_for_ai_proposal(self):
        sub = {"plan": "pro", "status": "trialing",
               "trial_ends_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()}
        result = run(require_feature("test-co", "ai_proposal", _mock_supabase(sub)))
        assert result["plan"] == "pro"

    def test_pro_active_allowed_for_ai_proposal(self):
        sub = {"plan": "pro", "status": "active"}
        result = run(require_feature("test-co", "ai_proposal", _mock_supabase(sub)))
        assert result["plan"] == "pro"

    def test_expired_trial_gets_402(self):
        sub = {"plan": "pro", "status": "trialing",
               "trial_ends_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "ai_proposal", _mock_supabase(sub)))
        assert exc.value.status_code == 402

    def test_missing_subscription_returns_402(self):
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "ai_proposal", _mock_supabase(None)))
        assert exc.value.status_code == 402

    def test_free_user_can_browse_tenders(self):
        result = run(require_feature("test-co", "browse_tenders", _mock_supabase(FREE_SUB)))
        assert result["plan"] == "free"

    def test_free_user_can_use_calculator(self):
        result = run(require_feature("test-co", "calculator", _mock_supabase(FREE_SUB)))
        assert result["plan"] == "free"

    def test_scale_gets_api_access(self):
        sub = {"plan": "scale", "status": "active"}
        result = run(require_feature("test-co", "api_access", _mock_supabase(sub)))
        assert result["plan"] == "scale"

    def test_pro_user_denied_api_access(self):
        sub = {"plan": "pro", "status": "active"}
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "api_access", _mock_supabase(sub)))
        assert exc.value.status_code == 402

    def test_402_detail_includes_feature_name(self):
        with pytest.raises(HTTPException) as exc:
            run(require_feature("test-co", "intelligence", _mock_supabase(FREE_SUB)))
        assert exc.value.detail["feature"] == "intelligence"
        assert exc.value.detail["current_plan"] == "free"
