"""Deterministic and defensive first-pass diagnostics for AEO Expert.

This module intentionally contains no model call. It measures observable source
signals so Hermes and the front end can distinguish evidence from interpretation.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import time
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse, urlunparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


BOT_USER_AGENT = "AEOExpertBot/1.0 (+https://aeoexpert.uk/bot)"
MAX_RESPONSE_BYTES = 1_000_000
MAX_REDIRECTS = 3
SUCCESS_LIMIT = 3
SUCCESS_WINDOW_SECONDS = 86_400


class DiagnosticError(ValueError):
    """A safe diagnostic error that can be returned to a visitor."""


class RobotsDenied(DiagnosticError):
    """The target site's robots policy does not permit the requested path."""


@dataclass
class FetchResult:
    final_url: str
    status: int
    content_type: str
    body: str
    redirects: list[str]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


class _PageSignals(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.counts = {tag: 0 for tag in ("h1", "h2", "h3", "p", "ul", "ol", "li", "article", "section")}
        self._script_type = ""
        self.schema_blocks: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered in self.counts:
            self.counts[lowered] += 1
        if lowered == "script":
            self._script_type = dict(attrs).get("type", "").lower()

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            self._script_type = ""

    def handle_data(self, data: str) -> None:
        if self._script_type == "application/ld+json":
            self.schema_blocks.append(data)
        else:
            cleaned = " ".join(data.split())
            if cleaned:
                self.text_parts.append(cleaned)


def _normalise_url(raw_url: str) -> str:
    value = raw_url.strip()
    if not value:
        raise DiagnosticError("Enter a public website address.")
    if "://" not in value:
        value = f"https://{value}"
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"}:
        raise DiagnosticError("Only http and https website addresses can be scanned.")
    if not parsed.hostname:
        raise DiagnosticError("Enter a complete public website address.")
    if parsed.username or parsed.password:
        raise DiagnosticError("Website addresses containing credentials cannot be scanned.")
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path or "/", "", parsed.query, ""))


def validate_public_url(raw_url: str) -> str:
    """Normalise a URL and reject destinations which could reach private services."""
    url = _normalise_url(raw_url)
    parsed = urlparse(url)
    hostname = parsed.hostname
    assert hostname is not None
    if hostname.lower() == "localhost" or hostname.lower().endswith(".localhost"):
        raise DiagnosticError("Local and private network addresses cannot be scanned.")
    try:
        addresses = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise DiagnosticError("The website address could not be resolved.") from error
    resolved = {entry[4][0] for entry in addresses}
    if not resolved:
        raise DiagnosticError("The website address could not be resolved.")
    for address in resolved:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise DiagnosticError("Local and private network addresses cannot be scanned.")
    return url


def _request_once(url: str, timeout: int = 10) -> tuple[int, dict[str, str], bytes]:
    request = Request(url, headers={"User-Agent": BOT_USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.1"})
    opener = build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        return error.code, dict(error.headers.items()), error.read(MAX_RESPONSE_BYTES + 1)
    except URLError as error:
        raise DiagnosticError("The website could not be reached safely.") from error


def safe_fetch(raw_url: str) -> FetchResult:
    """Fetch a single public page, checking every redirect destination."""
    current_url = validate_public_url(raw_url)
    redirects: list[str] = []
    for _ in range(MAX_REDIRECTS + 1):
        status, headers, body = _request_once(current_url)
        if len(body) > MAX_RESPONSE_BYTES:
            raise DiagnosticError("The page is too large for a first-pass Quick Skim.")
        if status in {301, 302, 303, 307, 308}:
            location = headers.get("Location") or headers.get("location")
            if not location:
                raise DiagnosticError("The website returned an invalid redirect.")
            if len(redirects) >= MAX_REDIRECTS:
                raise DiagnosticError("The website redirected too many times.")
            current_url = validate_public_url(urljoin(current_url, location))
            redirects.append(current_url)
            continue
        if status < 200 or status >= 400:
            raise DiagnosticError(f"The website returned HTTP {status}.")
        content_type = headers.get("Content-Type", headers.get("content-type", ""))
        if "html" not in content_type.lower() and "text/plain" not in content_type.lower():
            raise DiagnosticError("The website did not return an HTML page.")
        charset = "utf-8"
        match = re.search(r"charset=([^;]+)", content_type, re.I)
        if match:
            charset = match.group(1).strip()
        return FetchResult(current_url, status, content_type, body.decode(charset, errors="replace"), redirects)
    raise DiagnosticError("The website could not be reached safely.")


def _robots_allows(url: str) -> tuple[bool, str]:
    """Fetch and evaluate the small robots.txt subset required for one page."""
    parsed = urlparse(url)
    robots_url = urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
    try:
        result = safe_fetch(robots_url)
    except DiagnosticError:
        return True, "robots.txt unavailable; no restriction was observed"
    if result.status != 200:
        return True, "robots.txt unavailable; no restriction was observed"
    rules: list[tuple[str, str]] = []
    applies = False
    for raw_line in result.body.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            applies = value.lower() in {"*", "aeoexpertbot", "aeoexpertbot/1.0"}
        elif applies and key in {"allow", "disallow"}:
            rules.append((key, value))
    path = parsed.path or "/"
    matches = [(kind, rule) for kind, rule in rules if rule and path.startswith(rule)]
    if not matches:
        return True, "robots.txt permits the requested path"
    kind, rule = max(matches, key=lambda item: len(item[1]))
    return kind != "disallow", f"robots.txt {kind}s {rule}"


def _schema_types(schema_blocks: list[str]) -> list[str]:
    types: set[str] = set()
    for block in schema_blocks:
        try:
            value = json.loads(block)
        except json.JSONDecodeError:
            continue
        # JSON-LD may be a single entity or an @graph collection.
        items = value.get("@graph", value) if isinstance(value, dict) else value
        if isinstance(items, dict):
            items = [items]
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("@type"):
                    raw_type = item["@type"]
                    types.update(raw_type if isinstance(raw_type, list) else [raw_type])
    return sorted(str(item) for item in types)


def inspect_html(html: str) -> dict[str, Any]:
    parser = _PageSignals()
    parser.feed(html)
    text = " ".join(parser.text_parts)
    schema_types = _schema_types(parser.schema_blocks)
    number_of_stats = len(re.findall(r"(?<!\w)(?:£|\$)?\d+(?:\.\d+)?(?:%|\+|x|\s+(?:million|billion|years?))?", text, re.I))
    quote_count = text.count("\u201c") + text.count('"') // 2
    return {
        "semantic_counts": parser.counts,
        "schema_types": schema_types,
        "has_json_ld": bool(schema_types),
        "answer_structure": {
            "has_single_h1": parser.counts["h1"] == 1,
            "heading_count": parser.counts["h2"] + parser.counts["h3"],
            "paragraph_count": parser.counts["p"],
            "list_item_count": parser.counts["li"],
        },
        "evidence_signals": {
            "numeric_claim_candidates": number_of_stats,
            "quote_mark_candidates": quote_count,
        },
    }


def audit_local_repository(repo_root: Path) -> dict[str, Any]:
    """Audit only source-controlled site files; never claim public crawl status."""
    robots = (repo_root / "robots.txt").read_text(encoding="utf-8")
    sitemap = (repo_root / "sitemap.xml").read_text(encoding="utf-8")
    llms_exists = (repo_root / "llms.txt").is_file()
    llms_full_exists = (repo_root / "llms-full.txt").is_file()
    html = (repo_root / "index.html").read_text(encoding="utf-8")
    signals = inspect_html(html)
    allowed_bots = [bot for bot in ("Googlebot", "GPTBot", "OAI-SearchBot", "PerplexityBot", "ClaudeBot", "Google-Extended") if f"User-agent: {bot}" in robots]
    sitemap_url_count = sitemap.count("<loc>")
    return {
        "is_host_baseline": True,
        "target_domain": "aeoexpert.uk",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "measurement_scope": "local repository source audit; public deployment has not been requested or verified",
        "metrics": {
            "seo_findability": {
                "allowed_ai_bots": allowed_bots,
                "robots_allow_ai": len(allowed_bots) == 6,
                "sitemap_url_count": sitemap_url_count,
                "llms_txt_present": llms_exists,
                "llms_full_txt_present": llms_full_exists,
                "entity_graph_present": signals["has_json_ld"],
            },
            "aeo_readiness": signals["answer_structure"],
            "geo_trust": signals["evidence_signals"],
        },
        "schema_types": signals["schema_types"],
        "limits": [
            "This is a source audit, not a public-domain crawl.",
            "No engine-specific citation or recommendation metric has been measured.",
        ],
    }


def scan_public_page(raw_url: str, target_queries: str) -> dict[str, Any]:
    """Run one robots-aware page scan. Results are transient and never stored."""
    if not target_queries.strip():
        raise DiagnosticError("Enter at least one target buying question or keyword.")
    safe_url = validate_public_url(raw_url)
    allowed, robots_message = _robots_allows(safe_url)
    if not allowed:
        raise RobotsDenied("The target site's robots.txt does not permit a Quick Skim of that page.")
    page = safe_fetch(safe_url)
    signals = inspect_html(page.body)
    return {
        "target_url": page.final_url,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "measurement_scope": "one public HTML page; no AI-engine recommendation claim",
        "robots": robots_message,
        "http": {"status": page.status, "content_type": page.content_type, "redirect_count": len(page.redirects)},
        "signals": signals,
        "next_actions": [
            "Confirm the public page answers the supplied buying question directly near the relevant heading.",
            "Validate any structured-data types against the visible page content.",
            "Treat engine-by-engine citation testing as a separate, evidence-logged stage.",
        ],
    }


def serialise_fetch(result: FetchResult) -> dict[str, Any]:
    """Useful only for internal tests; body deliberately omitted."""
    return asdict(result) | {"body": "[OMITTED]"}
