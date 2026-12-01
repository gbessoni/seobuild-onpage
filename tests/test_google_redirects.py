"""Tests for v2.6.2: Google click-redirect URLs in organic results.

Fixture: a real DataForSEO response for "emergency plumber dallas" (US, en),
captured 2026-12-01, where all 8 organic results came back as
https://google.com/goto?url=<opaque> with domain "google.com".
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from lib.dataforseo import (
    DataForSEOClient,
    domain_from_breadcrumb,
    is_google_redirect,
    resolve_google_redirect,
)

FIXTURE = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "serp_google_goto_redirects.json").read_text()
)
RAW_ORGANIC = [i for i in FIXTURE["tasks"][0]["result"][0]["items"] if i["type"] == "organic"]


def test_is_google_redirect():
    assert is_google_redirect("https://google.com/goto?url=CAES123")
    assert is_google_redirect("https://www.google.com/goto?url=CAES123")
    assert is_google_redirect("https://www.google.com/url?q=https://example.com/")
    assert not is_google_redirect("https://www.google.com/maps/place/x")
    assert not is_google_redirect("https://example.com/goto?url=x")
    assert not is_google_redirect("")


def test_domain_from_breadcrumb():
    assert domain_from_breadcrumb("https://www.yelp.com › Home Services") == "www.yelp.com"
    assert domain_from_breadcrumb("https://plumbing.helpmeres.com") == "plumbing.helpmeres.com"
    assert domain_from_breadcrumb("http://dallascounty.businesslistus.com › claim-biz") == "dallascounty.businesslistus.com"
    assert domain_from_breadcrumb("1.5K+ followers") == ""
    assert domain_from_breadcrumb("") == ""


def test_old_style_redirect_resolves_without_network():
    assert resolve_google_redirect("https://www.google.com/url?q=https://example.com/page&sa=U") == "https://example.com/page"


def test_extract_serp_unwraps_redirects():
    first = RAW_ORGANIC[1]["url"]  # plumbing.helpmeres.com in the live run
    facebook = RAW_ORGANIC[3]["url"]  # breadcrumb "1.5K+ followers"
    calls = []

    def fake_resolver(url):
        calls.append(url)
        return "https://plumbing.helpmeres.com/" if url == first else None

    client = DataForSEOClient("x", "y", redirect_resolver=fake_resolver)
    serp = client._extract_serp(FIXTURE)
    organic = serp["organic"]

    assert len(organic) == 8
    # One at a time, stopping after two misses in a row (results 3 and 4 here).
    assert calls == [i["url"] for i in RAW_ORGANIC[:4]]
    assert not any(is_google_redirect(r["url"]) for r in organic)
    assert all(r["domain"] != "google.com" for r in organic)
    # Results after the stop still get their real domain from the breadcrumb.
    assert organic[4]["domain"] == "www.theservicegenie.net" and organic[4]["url"] == ""

    resolved = organic[1]
    assert resolved["url"] == "https://plumbing.helpmeres.com/"
    assert resolved["domain"] == "plumbing.helpmeres.com"

    # Unresolved: domain from breadcrumb, empty url so content parsing skips it.
    yelp = organic[2]
    assert yelp["url"] == "" and yelp["domain"] == "www.yelp.com"
    fb = organic[3]
    assert fb["url"] == "" and fb["domain"] == ""
    assert facebook in calls

    # Unchanged fields survive.
    assert organic[0]["title"] == RAW_ORGANIC[0]["title"]
    assert serp["paa"]


def test_plain_urls_are_left_alone():
    plain = json.loads(json.dumps(FIXTURE))
    for item in plain["tasks"][0]["result"][0]["items"]:
        if item["type"] == "organic":
            item["url"] = "https://www.example.com/page"
            item["domain"] = "www.example.com"
    calls = []
    client = DataForSEOClient("x", "y", redirect_resolver=lambda u: calls.append(u))
    serp = client._extract_serp(plain)
    assert calls == []
    assert all(r["url"] == "https://www.example.com/page" for r in serp["organic"])


def test_top_n_window_skips_unparsed_results():
    from research import _first_parsed, extract_target_ngrams

    content = [None, {"headings": ["Emergency plumber cost in Dallas"]}, None, {"headings": ["Emergency plumber cost guide"]}]
    assert [i for i, _ in _first_parsed(content, 3)] == [1, 3]
    ngrams = extract_target_ngrams(content, top_n_competitors=2, top_k=5)
    assert any(b["phrase"] == "emergency plumber" for b in ngrams["bigrams"])


if __name__ == "__main__":
    test_top_n_window_skips_unparsed_results()
    test_is_google_redirect()
    test_domain_from_breadcrumb()
    test_old_style_redirect_resolves_without_network()
    test_extract_serp_unwraps_redirects()
    test_plain_urls_are_left_alone()
    print("All tests passed.")
