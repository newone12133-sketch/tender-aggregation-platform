"""Regression tests for the optional-JWT bug class.

History:
- 2026-05-04 AM: get_optional_company_id() in tenders.py called jwt.decode(token,
  options={"verify_signature": False}) without the required key positional argument.
  python-jose raised TypeError, a bare `except:` swallowed it, the function returned
  None, and the /home page silently rendered null match scores instead of real numbers.
- Fixed in commit 9a7ca6c3.

These tests guard the contract: get_optional_company_id MUST NOT raise on malformed
tokens, and MUST return None for anything that isn't a valid JWT with a resolvable sub.
"""
import sys
import os

# Set required env vars before any backend imports trigger Settings validation
os.environ.setdefault("ANTHROPIC_API_KEY", "test-dummy")
os.environ.setdefault("SUPABASE_URL", "https://test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test-dummy")
os.environ.setdefault("CLERK_FRONTEND_API_URL", "https://test.clerk.dev")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from routers.tenders import get_optional_company_id


def test_returns_none_on_garbage_string():
    assert get_optional_company_id("Bearer not-a-jwt") is None


def test_returns_none_on_empty_string():
    assert get_optional_company_id("") is None


def test_returns_none_on_none():
    assert get_optional_company_id(None) is None


def test_returns_none_on_three_dot_garbage():
    # Shape of a JWT but not actually one
    assert get_optional_company_id("Bearer aaa.bbb.ccc") is None


def test_does_not_raise_on_any_input():
    """Whatever happens, get_optional_company_id must not raise."""
    for bad in [
        "", None, "x", "Bearer x.y.z", "Bearer {}", "Bearer null",
        "Bearer undefined", "not-bearer-prefix",
    ]:
        try:
            result = get_optional_company_id(bad)
        except Exception as e:
            pytest.fail(f"get_optional_company_id raised on input {bad!r}: {e}")
        assert result is None or isinstance(result, str)
