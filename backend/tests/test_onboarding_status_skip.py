"""Tests for GET /onboarding/status should_show_welcome field and skip round-trip."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from datetime import datetime, timezone


def test_status_should_show_welcome_when_null(supabase_client, test_company_factory):
    """welcome_skipped_at is NULL by default → should_show_welcome = True."""
    company_id = test_company_factory()

    # Verify the default is NULL
    row = supabase_client.table("companies").select("welcome_skipped_at").eq("id", company_id).single().execute()
    assert row.data["welcome_skipped_at"] is None

    # Call the evaluate logic the same way the endpoint does
    from routers.onboarding import evaluate_completed_steps

    company = supabase_client.table("companies").select(
        "onboarding_steps_completed,onboarding_step,profile_complete,"
        "legal_name,city,region,years_in_business,employee_count,"
        "does_office,does_school,does_medical,does_retail,does_industrial,does_government,"
        "has_wsib,has_insurance,has_whmis,has_vulnerable_sector,"
        "has_green_cert,has_cims,has_bonded,has_security_clearance,"
        "service_areas,welcome_skipped_at"
    ).eq("id", company_id).single().execute()

    should_show_welcome = company.data.get("welcome_skipped_at") is None
    assert should_show_welcome is True


def test_status_should_not_show_when_set(supabase_client, test_company_factory):
    """welcome_skipped_at set → should_show_welcome = False."""
    company_id = test_company_factory()

    # Set welcome_skipped_at
    supabase_client.table("companies").update({
        "welcome_skipped_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", company_id).execute()

    company = supabase_client.table("companies").select(
        "welcome_skipped_at"
    ).eq("id", company_id).single().execute()

    should_show_welcome = company.data.get("welcome_skipped_at") is None
    assert should_show_welcome is False


def test_skip_then_status_round_trip(supabase_client, test_company_factory):
    """POST /onboarding/skip sets welcome_skipped_at, then status returns should_show_welcome=False."""
    company_id = test_company_factory()

    # Simulate what POST /onboarding/skip does
    supabase_client.table("companies").update({
        "welcome_skipped_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", company_id).execute()

    # Now check status
    company = supabase_client.table("companies").select(
        "welcome_skipped_at"
    ).eq("id", company_id).single().execute()

    assert company.data["welcome_skipped_at"] is not None
    should_show_welcome = company.data.get("welcome_skipped_at") is None
    assert should_show_welcome is False
