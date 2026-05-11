"""Post-migration regression tests: verify OECM dict rows are now arrays."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest


@pytest.fixture(scope="module")
def sb():
    from supabase import create_client
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])


def test_zero_object_rows(sb):
    """No dict-shaped service_areas should remain after migration."""
    object_count = 0
    offset = 0
    batch = 1000
    while True:
        chunk = sb.table("companies").select("id,service_areas").range(offset, offset + batch - 1).execute()
        for c in (chunk.data or []):
            if isinstance(c.get("service_areas"), dict):
                object_count += 1
        if len(chunk.data or []) < batch:
            break
        offset += batch
    assert object_count == 0, f"{object_count} object-shaped rows still exist"


def test_29_in_backup():
    """Backup JSON should contain exactly 29 rows."""
    import json
    backup_path = os.path.join(os.path.dirname(__file__), "..", "migrations", "oecm_service_areas_backup_2026_05_09.json")
    with open(backup_path) as f:
        backup = json.load(f)
    assert len(backup) == 29


def test_ank_specific_row(sb):
    """ANK Maintenance Services should have 49 cities post-migration."""
    row = sb.table("companies").select("service_areas").eq("id", "535d4171-b922-4a07-944c-ae071acedc1a").single().execute()
    assert isinstance(row.data["service_areas"], list)
    assert len(row.data["service_areas"]) == 49


def test_sunshine_specific_row(sb):
    """Sunshine Building Maintenance should have 6 cities post-migration."""
    row = sb.table("companies").select("service_areas").eq("id", "1a987718-c42b-42fe-89db-b5e527f058fa").single().execute()
    assert isinstance(row.data["service_areas"], list)
    assert len(row.data["service_areas"]) == 6
