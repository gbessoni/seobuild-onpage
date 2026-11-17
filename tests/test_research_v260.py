"""Tests for v2.6.0 rules surfaced to the agent through research.py
STRUCTURAL_DIRECTIVES (added in v2.6.1): semantic variance and crawlable
credentials.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from research import STRUCTURAL_DIRECTIVES, load_mock_data


def test_semantic_variance_directive():
    d = STRUCTURAL_DIRECTIVES["semantic_variance_check"]
    assert "Primary GBP Category" in d
    assert "service plus city" in d
    assert "Every H2" in d
    for banned in ("blog filler", "industry history", "portfolio", "legal"):
        assert banned in d
    # The variance threshold must never be reported as a measured number.
    assert "not a computed metric" in d


def test_crawlable_credentials_directive():
    d = STRUCTURAL_DIRECTIVES["crawlable_credentials"]
    assert "Credentials and Licensing" in d
    assert "crawlable HTML text" in d
    assert "issuing authority" in d
    assert "NEVER inside an image" in d
    assert "SVG" in d
    assert "{{VERIFY}}" in d
    assert "never invent a license number" in d


def test_all_required_directives_present():
    for key in (
        "semantic_variance_check",
        "crawlable_credentials",
        "anti_nlp_stuffing",
        "max_dom_nesting_depth",
    ):
        assert key in STRUCTURAL_DIRECTIVES, key


def test_mock_mode_runs_and_carries_directives():
    """Regression: load_mock_data referenced an undefined `args` from v2.2.0
    until v2.6.1, so `research.py --mock` crashed with NameError."""
    out = load_mock_data("test keyword")
    assert out["source"] == "mock"
    assert out["affiliate"] == {"mode": "none"}
    assert "semantic_variance_check" in out["structural_directives"]
    assert "crawlable_credentials" in out["structural_directives"]
    linked = load_mock_data("test keyword", "https://partner.example.com/ref")
    assert linked["affiliate"]["mode"] == "affiliate"


def test_directives_have_no_em_dashes():
    for key, value in STRUCTURAL_DIRECTIVES.items():
        if isinstance(value, str):
            assert chr(0x2014) not in value, key


if __name__ == "__main__":
    test_semantic_variance_directive()
    test_crawlable_credentials_directive()
    test_all_required_directives_present()
    test_mock_mode_runs_and_carries_directives()
    test_directives_have_no_em_dashes()
    print("All tests passed.")
