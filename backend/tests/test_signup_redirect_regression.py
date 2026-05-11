"""Regression test: sign-up page must redirect to /welcome, not /home."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


def test_signup_page_redirects_to_welcome_not_home():
    path = Path(__file__).parents[2] / "frontend" / "app" / "(public)" / "sign-up" / "page.jsx"
    assert path.exists(), f"sign-up page not at expected path: {path}"
    content = path.read_text()
    # Must redirect to /welcome on success
    assert 'router.push("/welcome")' in content, 'Expected router.push("/welcome") in sign-up page'
    # Must NOT have a /home redirect
    if 'router.push("/home")' in content:
        pytest.fail('Found router.push("/home") in sign-up page — should be /welcome only')
