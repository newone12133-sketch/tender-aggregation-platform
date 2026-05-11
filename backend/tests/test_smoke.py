import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from conftest import PRODUCTION_USER_ID_BLACKLIST


def test_blacklist_has_three_uuids():
    assert len(PRODUCTION_USER_ID_BLACKLIST) == 3


def test_factory_creates_and_cleans_up(test_company_factory, supabase_client):
    cid = test_company_factory()
    assert cid is not None
    found = supabase_client.table("companies").select("id").eq("id", cid).execute()
    assert len(found.data) == 1, f"row {cid} should exist post-create"


def test_factory_rejects_blacklist_id(test_company_factory):
    with pytest.raises(BaseException):
        test_company_factory(id="37990389-cd62-46ee-8678-1d6b2dbc2fba")
