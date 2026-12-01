"""
DataForSEO API client for SEO-AGI.
Handles SERP results, keyword data, People Also Ask, and content parsing.
"""

import json
import base64
import re
import urllib.parse
import urllib.request
import urllib.error
from typing import Callable, Optional

# Since late 2026 Google often serves organic results through its own click
# redirect (https://google.com/goto?url=<opaque>), and DataForSEO passes that
# through as the result's `url`, with `domain` = "google.com". The destination
# is encrypted in the link, so the only way to the real page is to follow the
# redirect. `breadcrumb` usually still starts with the real site.
_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def is_google_redirect(url: str) -> bool:
    try:
        p = urllib.parse.urlparse(url or "")
    except ValueError:
        return False
    host = (p.hostname or "").lower()
    google = host == "google.com" or host.endswith(".google.com")
    return google and p.path in ("/goto", "/url")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_google_redirect(url: str, max_hops: int = 5, timeout: float = 10.0) -> Optional[str]:
    """Follow a Google click redirect until it leaves google.com.

    Reads only Location headers; never downloads the destination page.
    Returns the real URL, or None if it cannot be resolved.
    """
    # Old-style /url?q=<real url> carries the destination in the clear.
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    for key in ("q", "url"):
        for value in q.get(key, []):
            if value.startswith(("http://", "https://")):
                return value

    opener = urllib.request.build_opener(_NoRedirect)
    current = url
    for _ in range(max_hops):
        if not is_google_redirect(current):
            return current
        req = urllib.request.Request(current, headers={"User-Agent": _BROWSER_UA})
        try:
            opener.open(req, timeout=timeout).close()
            return None  # Google answered itself instead of redirecting
        except urllib.error.HTTPError as e:
            location = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
            if not location:
                return None
            current = urllib.parse.urljoin(current, location)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None
    return None if is_google_redirect(current) else current


def domain_from_breadcrumb(breadcrumb: str) -> str:
    """'https://www.yelp.com › Home Services' -> 'www.yelp.com'. '' when it names no site."""
    m = re.match(r"\s*(https?://[^\s›]+)", breadcrumb or "")
    if not m:
        return ""
    return (urllib.parse.urlparse(m.group(1)).hostname or "").lower()


class DataForSEOClient:
    """Client for DataForSEO REST API v3."""

    BASE_URL = "https://api.dataforseo.com/v3"
    TIMEOUT_SECONDS = 90
    MAX_REDIRECT_MISSES = 2

    def __init__(
        self,
        login: str,
        password: str,
        redirect_resolver: Callable[[str], Optional[str]] = resolve_google_redirect,
    ):
        self.login = login
        self.password = password
        self._auth_header = self._make_auth_header(login, password)
        self._resolve_redirect = redirect_resolver

    @staticmethod
    def _make_auth_header(login: str, password: str) -> str:
        token = base64.b64encode(f"{login}:{password}".encode()).decode()
        return f"Basic {token}"

    def _request(self, endpoint: str, payload: list[dict]) -> dict:
        """Make a POST request to DataForSEO API."""
        url = f"{self.BASE_URL}{endpoint}"
        data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Authorization": self._auth_header,
                "Content-Type": "application/json",
            },
            method="POST",
        )

        # Live endpoints sometimes take well over 30s. A read timeout used to
        # escape as a bare TimeoutError and crash the run; now it is retried
        # once and then reported like any other connection error.
        attempts = 2
        for attempt in range(1, attempts + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.TIMEOUT_SECONDS) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                body = e.read().decode() if e.fp else ""
                raise RuntimeError(
                    f"DataForSEO API error {e.code}: {body}"
                ) from e
            except urllib.error.URLError as e:
                raise RuntimeError(
                    f"DataForSEO connection error: {e.reason}"
                ) from e
            except TimeoutError as e:
                if attempt == attempts:
                    raise RuntimeError(
                        f"DataForSEO timed out after {self.TIMEOUT_SECONDS}s "
                        f"({attempts} attempts) on {endpoint}"
                    ) from e

    def serp_live(
        self,
        keyword: str,
        location_code: int = 2840,
        language_code: str = "en",
        depth: int = 10,
    ) -> dict:
        """
        Get live SERP results for a keyword.
        Returns organic results with position, URL, title, description.
        """
        payload = [
            {
                "keyword": keyword,
                "location_code": location_code,
                "language_code": language_code,
                "depth": depth,
                "se_type": "organic",
            }
        ]
        result = self._request(
            "/serp/google/organic/live/advanced", payload
        )
        return self._extract_serp(result)

    def related_keywords(
        self,
        keyword: str,
        location_code: int = 2840,
        language_code: str = "en",
        limit: int = 30,
    ) -> list[dict]:
        """Get related keywords with search volume and difficulty."""
        payload = [
            {
                "keyword": keyword,
                "location_code": location_code,
                "language_code": language_code,
                "limit": limit,
            }
        ]
        result = self._request(
            "/dataforseo_labs/google/related_keywords/live", payload
        )
        return self._extract_keywords(result)

    def keyword_suggestions(
        self,
        keyword: str,
        location_code: int = 2840,
        language_code: str = "en",
        limit: int = 30,
    ) -> list[dict]:
        """Get keyword suggestions (broader ideation)."""
        payload = [
            {
                "keyword": keyword,
                "location_code": location_code,
                "language_code": language_code,
                "limit": limit,
            }
        ]
        result = self._request(
            "/dataforseo_labs/google/keyword_suggestions/live", payload
        )
        return self._extract_keywords(result)

    def content_parse(self, url: str) -> Optional[dict]:
        """Parse content from a URL (headings, word count, structure)."""
        payload = [{"url": url}]
        try:
            result = self._request(
                "/on_page/content_parsing/live", payload
            )
            return self._extract_content(result)
        except RuntimeError:
            return None

    def _extract_serp(self, raw: dict) -> dict:
        """Extract clean SERP data from API response."""
        tasks = raw.get("tasks", [])
        if not tasks:
            return {"organic": [], "paa": [], "featured_snippet": None}

        result = tasks[0].get("result", [])
        if not result:
            return {"organic": [], "paa": [], "featured_snippet": None}

        items = result[0].get("items") or []

        organic = []
        paa_questions = []
        featured_snippet = None

        for item in items:
            item_type = item.get("type", "")

            if item_type == "organic":
                organic.append(
                    {
                        "position": item.get("rank_absolute", 0),
                        "url": item.get("url", ""),
                        "domain": item.get("domain", ""),
                        "title": item.get("title", ""),
                        "description": item.get("description", ""),
                        # DataForSEO surfaces query-matched bolded snippet
                        # phrases in `highlighted` (list of strings).
                        # These are the snippet entities we mine for the
                        # Meta Entity Isolation check (v1.7.1).
                        "highlighted": item.get("highlighted") or [],
                    }
                )

            elif item_type == "people_also_ask":
                for paa_item in item.get("items") or []:
                    q = paa_item.get("title", "")
                    if q:
                        paa_questions.append(q)

            elif item_type == "featured_snippet":
                featured_snippet = {
                    "url": item.get("url", ""),
                    "title": item.get("title", ""),
                    "description": item.get("description", ""),
                }

        self._unwrap_google_redirects(organic, items, featured_snippet)

        return {
            "organic": organic,
            "paa": paa_questions,
            "featured_snippet": featured_snippet,
            "total_results": result[0].get("se_results_count", 0),
        }

    def _unwrap_google_redirects(self, organic: list[dict], items: list[dict], featured_snippet: Optional[dict]) -> None:
        """Replace Google click-redirect URLs with the real page, in place.

        Unresolvable results keep a best-effort domain from the breadcrumb and an
        empty url, which the content-parsing step already skips.
        """
        raw_organic = [i for i in items if i.get("type") == "organic"]
        targets = [r for r in organic if is_google_redirect(r.get("url", ""))]
        snippet_wrapped = bool(featured_snippet and is_google_redirect(featured_snippet.get("url", "")))
        if not targets and not snippet_wrapped:
            return

        # One at a time, and stop after two misses in a row: Google follows only a
        # few of these redirects per burst and then serves its own page instead.
        # The rest fall back to the breadcrumb domain rather than retrying.
        urls = [r["url"] for r in targets] + ([featured_snippet["url"]] if snippet_wrapped else [])
        resolved: dict[str, Optional[str]] = {}
        misses = 0
        for u in urls:
            if misses >= self.MAX_REDIRECT_MISSES:
                resolved[u] = None
                continue
            resolved[u] = self._resolve_redirect(u)
            misses = 0 if resolved[u] else misses + 1

        breadcrumbs = {
            (i.get("url") or ""): i.get("breadcrumb") or "" for i in raw_organic
        }
        for r in targets:
            real = resolved.get(r["url"])
            if real:
                r["domain"] = (urllib.parse.urlparse(real).hostname or "").lower()
                r["url"] = real
            else:
                r["domain"] = domain_from_breadcrumb(breadcrumbs.get(r["url"], ""))
                r["url"] = ""
        if snippet_wrapped:
            featured_snippet["url"] = resolved.get(featured_snippet["url"]) or ""

    def _extract_keywords(self, raw: dict) -> list[dict]:
        """Extract keyword data from labs API response."""
        tasks = raw.get("tasks", [])
        if not tasks:
            return []

        result = tasks[0].get("result", [])
        if not result:
            return []

        items = result[0].get("items") or []
        keywords = []

        for item in items:
            kw_data = item.get("keyword_data", item)
            keyword_info = kw_data.get("keyword_info") or {}
            keywords.append(
                {
                    "keyword": kw_data.get("keyword", ""),
                    "volume": keyword_info.get("search_volume") or 0,
                    "cpc": keyword_info.get("cpc") or 0,
                    "competition": keyword_info.get("competition") or 0,
                    "difficulty": (kw_data.get(
                        "keyword_properties", {}
                    ) or {}).get("keyword_difficulty") or 0,
                }
            )

        return sorted(keywords, key=lambda x: x["volume"], reverse=True)

    def _extract_content(self, raw: dict) -> Optional[dict]:
        """Extract content structure from on-page parsing.

        DataForSEO's content_parsing/live response shape (as of v0.1.20260420):

            tasks[0].result[0].items[0]
              .page_content
                .header           -- {primary_content, secondary_content}
                .main_topic[]     -- each: {h_title, main_title, level, primary_content[]}
                .secondary_topic[] -- each: {h_title, level, ...}
                .footer
              .page_as_markdown   -- full rendered markdown of the page

        There are no flat h1/h2/h3 arrays and no plain_text_word_count field.
        Headings come from main_topic + secondary_topic items keyed by `level`.
        Word count is computed from the markdown body.
        """
        tasks = raw.get("tasks", [])
        if not tasks:
            return None

        result = tasks[0].get("result", [])
        if not result:
            return None

        items = result[0].get("items") or []
        if not items:
            return None

        item = items[0]
        page = item.get("page_content", {}) or {}
        markdown = item.get("page_as_markdown", "") or ""

        return {
            "title": self._extract_title(page, markdown),
            "word_count": self._count_words(page, markdown),
            "headings": self._extract_headings(page),
            "plain_text_size": len(markdown),
            "links": self._extract_links(page),
        }

    @staticmethod
    def _extract_links(page_content: dict) -> list[dict]:
        """Extract anchor text + URL pairs from the content_parsing topic
        tree. DataForSEO stores links inside `primary_content[].urls[]`
        on both main_topic and secondary_topic items, with each url object
        carrying `url` and `anchor_text` fields. Used by missing_spokes
        extraction in research.py (v1.9.1)."""
        links: list[dict] = []
        for bucket in ("main_topic", "secondary_topic"):
            for topic in page_content.get(bucket) or []:
                for entry in topic.get("primary_content") or []:
                    for u in (entry or {}).get("urls") or []:
                        anchor = ((u or {}).get("anchor_text") or "").strip()
                        url = ((u or {}).get("url") or "").strip()
                        if anchor and url:
                            links.append({"text": anchor, "url": url})
        return links

    @staticmethod
    def _extract_title(page_content: dict, markdown: str) -> str:
        """Best-effort title: first H1 in markdown, else first main_topic h_title."""
        # Try markdown H1 first (most reliable)
        for line in markdown.splitlines():
            if line.startswith("# ") and not line.startswith("## "):
                return line[2:].strip()
        # Fallback: first main_topic h_title
        for topic in page_content.get("main_topic") or []:
            ht = topic.get("h_title")
            if ht:
                return ht
        return ""

    @staticmethod
    def _count_words(page_content: dict, markdown: str) -> int:
        """Count words from rendered markdown (headings + body text)."""
        if markdown:
            # Strip markdown syntax noise then split on whitespace
            import re
            text = re.sub(r"[`*_#>\[\]()!|-]+", " ", markdown)
            return len([w for w in text.split() if w.strip()])
        # Fallback: walk topic primary_content text
        words = 0
        for bucket in ("main_topic", "secondary_topic"):
            for topic in page_content.get(bucket) or []:
                for entry in topic.get("primary_content") or []:
                    text = (entry or {}).get("text") or ""
                    words += len(text.split())
        return words

    @staticmethod
    def _extract_headings(page_content: dict) -> list[str]:
        """Pull heading tags from parsed content.

        DataForSEO returns headings inside main_topic[] and secondary_topic[]
        as objects with `h_title` (text) and `level` (int 1-6, where 2 = H2).
        We surface them as 'H{level}: {text}' strings for the analyzer.
        """
        headings: list[str] = []
        for bucket in ("main_topic", "secondary_topic"):
            for topic in page_content.get(bucket) or []:
                title = (topic.get("h_title") or "").strip()
                if not title:
                    continue
                level = topic.get("level")
                if not isinstance(level, int) or level < 1 or level > 6:
                    level = 2  # safe default
                headings.append(f"H{level}: {title}")
        return headings
