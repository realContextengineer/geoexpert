#!/usr/bin/env python3
"""Render approved AEO Expert releases through fixed, allow-listed templates."""

from __future__ import annotations

import argparse
import email.utils
import html
import json
import os
import re
import socket
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from string import Template
from typing import Any
from urllib.parse import urlparse
from xml.etree import ElementTree

from control_client import ControlPlaneClient, ControlPlaneError


REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO_ROOT / "insights" / "articles.json"
INDEX_PATH = REPO_ROOT / "insights" / "index.html"
RSS_PATH = REPO_ROOT / "insights" / "rss.xml"
SITEMAP_PATH = REPO_ROOT / "sitemap.xml"
LLMS_PATH = REPO_ROOT / "llms.txt"
TEMPLATE_PATH = REPO_ROOT / "templates" / "insight-article.html"
WORKER_ID = f"aeo-publisher-{socket.gethostname().split('.')[0]}-{os.getpid()}"

CATEGORY_NAMES = {
    "aeo-foundations": "AEO foundations",
    "geo-citation": "GEO citation research",
    "schema-technical-seo": "Schema & technical SEO",
    "measurement": "Measurement & case evidence",
}
CATEGORY_MARKERS = {
    "aeo-foundations": ("GENERATED_LIBRARY_AEO_START", "GENERATED_LIBRARY_AEO_END"),
    "geo-citation": ("GENERATED_LIBRARY_GEO_START", "GENERATED_LIBRARY_GEO_END"),
    "schema-technical-seo": ("GENERATED_LIBRARY_SCHEMA_START", "GENERATED_LIBRARY_SCHEMA_END"),
    "measurement": ("GENERATED_LIBRARY_MEASUREMENT_START", "GENERATED_LIBRARY_MEASUREMENT_END"),
}
MARKER_CLASS = {
    "aeo-foundations": "marker-aeo",
    "geo-citation": "marker-geo",
    "schema-technical-seo": "marker-seo",
    "measurement": "marker-measurement",
}


def _run(command: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=check,
    )


def _slug(value: str) -> str:
    return re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", value.lower().strip()))[:100]


def _inline_markdown(value: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in re.finditer(r"\[([^\]]{1,300})\]\((https?://[^)\s]{1,1000})\)", value):
        parts.append(html.escape(value[cursor : match.start()]))
        label = html.escape(match.group(1))
        url = match.group(2)
        parsed = urlparse(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            parts.append(
                f'<a href="{html.escape(url, quote=True)}" rel="noopener noreferrer">{label} <span aria-hidden="true">↗</span></a>'
            )
        else:
            parts.append(label)
        cursor = match.end()
    parts.append(html.escape(value[cursor:]))
    rendered = "".join(parts)
    rendered = re.sub(r"\*\*([^*]{1,500})\*\*", r"<strong>\1</strong>", rendered)
    rendered = re.sub(r"`([^`]{1,300})`", r"<code>\1</code>", rendered)
    return rendered


def render_markdown(markdown: str) -> str:
    """Render a deliberately small, escaped Markdown subset."""
    lines = markdown.replace("\r\n", "\n").split("\n")
    output: list[str] = []
    paragraph: list[str] = []
    list_kind: str | None = None
    section_open = False
    section_number = 0

    def flush_paragraph() -> None:
        if paragraph:
            output.append(f"<p>{_inline_markdown(' '.join(paragraph))}</p>")
            paragraph.clear()

    def close_list() -> None:
        nonlocal list_kind
        if list_kind:
            output.append(f"</{list_kind}>")
            list_kind = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            flush_paragraph()
            close_list()
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            flush_paragraph()
            close_list()
            if section_open:
                output.append("</section>")
            level = 2 if len(heading.group(1)) <= 2 else 3
            title = heading.group(2).strip()
            section_number += 1
            anchor = _slug(re.sub(r"[*_`]", "", title)) or f"section-{section_number}"
            output.append(
                f'<section id="{anchor}" class="scroll-mt-32">'
                f'<p class="article-kicker">{section_number:02d} / RESEARCH NOTE</p>'
                f"<h{level}>{_inline_markdown(title)}</h{level}>"
            )
            section_open = True
            continue
        bullet = re.match(r"^[-*]\s+(.+)$", line)
        numbered = re.match(r"^\d+[.)]\s+(.+)$", line)
        if bullet or numbered:
            flush_paragraph()
            required_kind = "ul" if bullet else "ol"
            if list_kind != required_kind:
                close_list()
                list_kind = required_kind
                css_class = "article-sources" if required_kind == "ul" else "article-steps"
                output.append(f'<{required_kind} class="{css_class}">')
            text = (bullet or numbered).group(1)
            output.append(f"<li>{_inline_markdown(text)}</li>")
            continue
        if line.startswith("> "):
            flush_paragraph()
            close_list()
            output.append(f'<p class="article-answer">{_inline_markdown(line[2:])}</p>')
            continue
        paragraph.append(line)

    flush_paragraph()
    close_list()
    if section_open:
        output.append("</section>")
    return "\n".join(output)


def _replace_slot(text: str, start_name: str, end_name: str, content: str) -> str:
    start = f"<!-- {start_name} -->"
    end = f"<!-- {end_name} -->"
    if text.count(start) != 1 or text.count(end) != 1:
        raise RuntimeError(f"Generated slot {start_name} is missing or duplicated.")
    before, remainder = text.split(start, 1)
    _, after = remainder.split(end, 1)
    body = f"\n{content.rstrip()}\n" if content.strip() else "\n"
    return f"{before}{start}{body}{end}{after}"


def _load_manifest() -> list[dict[str, Any]]:
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    articles = data.get("articles")
    if not isinstance(articles, list):
        raise RuntimeError("Insights manifest is invalid.")
    return [item for item in articles if isinstance(item, dict)]


def _write_manifest(articles: list[dict[str, Any]]) -> None:
    MANIFEST_PATH.write_text(
        json.dumps({"articles": articles}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _date(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _item_list_schema(articles: list[dict[str, Any]]) -> str:
    graph = [
        {
            "@type": "Organization",
            "@id": "https://aeoexpert.uk/#organization",
            "name": "AEO Expert",
            "url": "https://aeoexpert.uk/",
            "email": "hello@aeoexpert.uk",
        },
        {
            "@type": "WebSite",
            "@id": "https://aeoexpert.uk/#website",
            "url": "https://aeoexpert.uk/",
            "name": "AEO Expert",
            "publisher": {"@id": "https://aeoexpert.uk/#organization"},
            "inLanguage": "en-GB",
        },
        {
            "@type": "CollectionPage",
            "@id": "https://aeoexpert.uk/insights/#page",
            "url": "https://aeoexpert.uk/insights/",
            "name": "The Answer Layer — AEO Expert Insights",
            "isPartOf": {"@id": "https://aeoexpert.uk/#website"},
            "mainEntity": {"@id": "https://aeoexpert.uk/insights/#articles"},
            "inLanguage": "en-GB",
        },
        {
            "@type": "ItemList",
            "@id": "https://aeoexpert.uk/insights/#articles",
            "name": "Published AEO Expert research",
            "numberOfItems": len(articles),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": index,
                    "url": f"https://aeoexpert.uk/insights/{item['slug']}/",
                    "name": item["title"],
                }
                for index, item in enumerate(articles, 1)
            ],
        },
    ]
    payload = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    return f'    <script type="application/ld+json">{payload}</script>'


def _render_stream(articles: list[dict[str, Any]]) -> str:
    rows = []
    for item in articles:
        if not item.get("generated"):
            continue
        date = _date(item["published_at"])
        marker = MARKER_CLASS.get(item["category_slug"], "marker-aeo")
        initial = html.escape(CATEGORY_NAMES.get(item["category_slug"], "AEO")[0])
        rows.append(
            '                <article class="journal-row">\n'
            f'                  <div class="journal-row-marker {marker}" aria-hidden="true">{initial}</div>\n'
            "                  <div>\n"
            f'                    <div class="journal-row-meta"><span>{html.escape(item["category_name"].upper())} · {item["reading_minutes"]} MIN READ</span>'
            f'<time datetime="{date.date().isoformat()}">{date.strftime("%d %b %Y").upper()}</time></div>\n'
            f'                    <h3><a href="{html.escape(item["slug"])}/">{html.escape(item["title"])}</a></h3>\n'
            f'                    <p>{html.escape(item["excerpt"])}</p>\n'
            "                  </div>\n"
            '                  <span class="journal-arrow" aria-hidden="true">→</span>\n'
            "                </article>"
        )
    return "\n\n".join(rows)


def _render_library(articles: list[dict[str, Any]], category_slug: str) -> str:
    return "\n".join(
        f'                    <a class="library-entry" href="{html.escape(item["slug"])}/">'
        f'<span>{html.escape(item["title"])}</span>'
        f'<small>{html.escape(item["category_name"])} · {item["reading_minutes"]} min read</small>'
        '<b aria-hidden="true">→</b></a>'
        for item in articles
        if item.get("generated") and item.get("category_slug") == category_slug
    )


def _render_archive(articles: list[dict[str, Any]]) -> str:
    months: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in articles:
        months[_date(item["published_at"]).strftime("%B %Y")].append(item)
    blocks = []
    for index, (month, items) in enumerate(months.items()):
        links = "".join(
            f'<a href="{html.escape(item["slug"])}/">{_date(item["published_at"]).strftime("%d %b")} · '
            f'{html.escape(item["title"])} <b aria-hidden="true">→</b></a>'
            for item in items
        )
        blocks.append(
            f'                <details class="archive-month"{" open" if index == 0 else ""}>\n'
            f"                  <summary><span>{html.escape(month)}</span><span>{len(items)} published "
            f'note{"s" if len(items) != 1 else ""}</span><span aria-hidden="true">+</span></summary>\n'
            f"                  <div>{links}</div>\n"
            "                </details>"
        )
    return "\n".join(blocks)


def update_indexes(articles: list[dict[str, Any]]) -> list[Path]:
    index_text = INDEX_PATH.read_text(encoding="utf-8")
    index_text = _replace_slot(
        index_text,
        "GENERATED_INSIGHTS_SCHEMA_START",
        "GENERATED_INSIGHTS_SCHEMA_END",
        _item_list_schema(articles),
    )
    index_text = _replace_slot(
        index_text,
        "GENERATED_INSIGHTS_STREAM_START",
        "GENERATED_INSIGHTS_STREAM_END",
        _render_stream(articles),
    )
    for slug, (start, end) in CATEGORY_MARKERS.items():
        index_text = _replace_slot(index_text, start, end, _render_library(articles, slug))
    index_text = _replace_slot(
        index_text,
        "GENERATED_INSIGHTS_ARCHIVE_START",
        "GENERATED_INSIGHTS_ARCHIVE_END",
        _render_archive(articles),
    )
    index_text = _replace_slot(
        index_text,
        "GENERATED_INSIGHTS_PAGINATION_START",
        "GENERATED_INSIGHTS_PAGINATION_END",
        f'              <nav class="journal-pagination mt-5" aria-label="Insights pagination"><span>PAGE 01</span><span>1–{len(articles)} OF {len(articles)} PUBLISHED</span></nav>',
    )
    INDEX_PATH.write_text(index_text, encoding="utf-8")

    newest = _date(articles[0]["published_at"])
    rss_items = []
    for item in articles:
        published = _date(item["published_at"])
        url = f"https://aeoexpert.uk/insights/{item['slug']}/"
        rss_items.append(
            "    <item>\n"
            f"      <title>{html.escape(item['title'])}</title>\n"
            f"      <link>{url}</link>\n"
            f"      <guid isPermaLink=\"true\">{url}</guid>\n"
            f"      <pubDate>{email.utils.format_datetime(published)}</pubDate>\n"
            f"      <category>{html.escape(item['category_name'])}</category>\n"
            f"      <description>{html.escape(item['excerpt'])}</description>\n"
            "    </item>"
        )
    RSS_PATH.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        "    <title>AEO Expert Insights</title>\n"
        "    <link>https://aeoexpert.uk/insights/</link>\n"
        "    <description>Evidence-led research and field notes about SEO, Answer Engine Optimisation, Generative Engine Optimisation and AI search visibility.</description>\n"
        "    <language>en-gb</language>\n"
        f"    <lastBuildDate>{email.utils.format_datetime(newest)}</lastBuildDate>\n"
        '    <atom:link href="https://aeoexpert.uk/insights/rss.xml" rel="self" type="application/rss+xml" />\n'
        + "\n".join(rss_items)
        + "\n  </channel>\n</rss>\n",
        encoding="utf-8",
    )

    sitemap_urls = [
        ("https://aeoexpert.uk/", articles[0]["updated_at"], "weekly", "1.0"),
        ("https://aeoexpert.uk/insights/", articles[0]["updated_at"], "weekly", "0.9"),
        *[
            (
                f"https://aeoexpert.uk/insights/{item['slug']}/",
                item["updated_at"],
                "monthly",
                "0.8",
            )
            for item in articles
        ],
    ]
    Sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url, updated, frequency, priority in sitemap_urls:
        Sitemap.extend(
            [
                "  <url>",
                f"    <loc>{url}</loc>",
                f"    <lastmod>{_date(updated).date().isoformat()}</lastmod>",
                f"    <changefreq>{frequency}</changefreq>",
                f"    <priority>{priority}</priority>",
                "  </url>",
            ]
        )
    Sitemap.append("</urlset>")
    SITEMAP_PATH.write_text("\n".join(Sitemap) + "\n", encoding="utf-8")

    llms_text = LLMS_PATH.read_text(encoding="utf-8")
    llms_lines = "\n".join(
        f"- [{item['title']}](https://aeoexpert.uk/insights/{item['slug']}/): {item['excerpt']}"
        for item in articles
        if item.get("generated")
    )
    llms_text = _replace_slot(
        llms_text,
        "GENERATED_INSIGHTS_LLMS_START",
        "GENERATED_INSIGHTS_LLMS_END",
        llms_lines,
    )
    LLMS_PATH.write_text(llms_text, encoding="utf-8")
    return [INDEX_PATH, RSS_PATH, SITEMAP_PATH, LLMS_PATH, MANIFEST_PATH]


def render_article(post: dict[str, Any]) -> tuple[dict[str, Any], list[Path]]:
    title = str(post.get("title") or "").strip()
    slug = _slug(str(post.get("slug") or title))
    body = str(post.get("body_markdown") or "").strip()
    if not title or not slug or not body:
        raise RuntimeError("Release post requires title, slug and body_markdown.")
    category_slug = str(post.get("category_slug") or "aeo-foundations")
    if category_slug not in CATEGORY_NAMES:
        raise RuntimeError("Release post has an unsupported category.")
    evidence = [
        str(item).strip()
        for item in (post.get("evidence_refs") or [])
        if isinstance(item, str) and item.strip()
    ][:40]
    if not evidence:
        raise RuntimeError("A publishable article must include at least one evidence reference.")
    if any(
        urlparse(ref).scheme not in {"https", "qdrant"}
        or ref.startswith("qdrant://") and not ref.startswith("qdrant://aeo_expert_evidence/")
        for ref in evidence
    ):
        raise RuntimeError("Evidence references must be HTTPS URLs or isolated AEO Qdrant references.")
    if "/Users/" in body or "file://" in body:
        raise RuntimeError("Article body contains a private local path.")

    published = datetime.now(timezone.utc)
    words = len(re.findall(r"\b[\w’'-]+\b", body))
    reading_minutes = max(1, round(words / 220))
    excerpt = str(post.get("excerpt") or "").strip()[:600]
    meta_description = str(post.get("meta_description") or excerpt).strip()[:320]
    seo_title = str(post.get("seo_title") or f"{title} — AEO Expert Insights").strip()[:180]
    canonical_url = f"https://aeoexpert.uk/insights/{slug}/"
    evidence_section = (
        '<section id="evidence" class="scroll-mt-32">'
        '<p class="article-kicker">SOURCES / EVIDENCE</p><h2>Sources and evidence references</h2>'
        '<ul class="article-sources">'
        + "".join(
            (
                f'<li><a href="{html.escape(ref, quote=True)}" rel="noopener noreferrer">'
                f'{html.escape(ref)} <span aria-hidden="true">↗</span></a></li>'
                if urlparse(ref).scheme in {"http", "https"}
                else f"<li>{html.escape(ref)}</li>"
            )
            for ref in evidence
        )
        + "</ul></section>"
    )
    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BlogPosting",
                "@id": f"{canonical_url}#article",
                "url": canonical_url,
                "headline": title,
                "description": meta_description,
                "datePublished": published.date().isoformat(),
                "dateModified": published.date().isoformat(),
                "author": {"@id": "https://aeoexpert.uk/#organization"},
                "publisher": {"@id": "https://aeoexpert.uk/#organization"},
                "articleSection": CATEGORY_NAMES[category_slug],
                "citation": evidence,
                "inLanguage": "en-GB",
            },
            {
                "@type": "BreadcrumbList",
                "@id": f"{canonical_url}#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": "https://aeoexpert.uk/"},
                    {"@type": "ListItem", "position": 2, "name": "Insights", "item": "https://aeoexpert.uk/insights/"},
                    {"@type": "ListItem", "position": 3, "name": title},
                ],
            },
        ],
    }
    substitutions = {
        "meta_description": html.escape(meta_description, quote=True),
        "canonical_url": html.escape(canonical_url, quote=True),
        "seo_title": html.escape(seo_title),
        "json_ld": json.dumps(json_ld, ensure_ascii=False).replace("</", "<\\/"),
        "category_name": html.escape(CATEGORY_NAMES[category_slug]),
        "kicker": html.escape(str(post.get("kicker") or CATEGORY_NAMES[category_slug]).upper()),
        "title": html.escape(title),
        "excerpt": html.escape(excerpt),
        "reading_minutes": str(reading_minutes),
        "published_date_iso": published.date().isoformat(),
        "published_date_display": published.strftime("%d %b %Y").upper(),
        "article_body": render_markdown(body),
        "evidence_section": evidence_section,
    }
    target = REPO_ROOT / "insights" / slug / "index.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(Template(TEMPLATE_PATH.read_text(encoding="utf-8")).substitute(substitutions), encoding="utf-8")

    article = {
        "slug": slug,
        "title": title,
        "kicker": str(post.get("kicker") or CATEGORY_NAMES[category_slug]),
        "excerpt": excerpt,
        "category_slug": category_slug,
        "category_name": CATEGORY_NAMES[category_slug],
        "published_at": published.isoformat().replace("+00:00", "Z"),
        "updated_at": published.isoformat().replace("+00:00", "Z"),
        "reading_minutes": reading_minutes,
        "generated": True,
    }
    articles = [item for item in _load_manifest() if item.get("slug") != slug]
    articles.append(article)
    articles.sort(key=lambda item: item["published_at"], reverse=True)
    _write_manifest(articles)
    changed = [target, *update_indexes(articles)]
    return article, changed


def validate_release(paths: list[Path]) -> None:
    ElementTree.parse(RSS_PATH)
    ElementTree.parse(SITEMAP_PATH)
    for path in paths:
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Generated file is missing or empty: {path}")
    index = INDEX_PATH.read_text(encoding="utf-8")
    if index.count("GENERATED_INSIGHTS_") < 6:
        raise RuntimeError("Insights generation markers were damaged.")


def git_release(paths: list[Path], slug: str) -> tuple[bool, dict[str, Any]]:
    push_enabled = os.environ.get("AEO_PUBLISH_PUSH", "").lower() in {"1", "true", "yes"}
    if not push_enabled:
        return False, {"mode": "local_render", "pushed": False}
    branch = os.environ.get("AEO_PUBLISH_BRANCH", "main")
    current_branch = _run(["git", "branch", "--show-current"]).stdout.strip()
    if current_branch != branch:
        raise RuntimeError(f"Publisher requires branch {branch}; current branch is {current_branch}.")
    relative_paths = sorted({str(path.relative_to(REPO_ROOT)) for path in paths})
    _run(["git", "add", "--", *relative_paths])
    _run(["git", "diff", "--cached", "--check"])
    commit = _run(["git", "commit", "-m", f"Publish insight: {slug}"]).stdout
    _run(["git", "push", "origin", branch])
    sha = _run(["git", "rev-parse", "HEAD"]).stdout.strip()
    return True, {"mode": "git_push", "pushed": True, "branch": branch, "commit_sha": sha, "commit_output": commit[-500:]}


def require_clean_publish_worktree() -> None:
    if os.environ.get("AEO_PUBLISH_PUSH", "").lower() not in {"1", "true", "yes"}:
        return
    dirty = _run(["git", "status", "--porcelain"]).stdout.strip()
    if dirty:
        raise RuntimeError("Automatic publication requires a clean Git worktree.")


def process_one(client: ControlPlaneClient) -> bool:
    release = client.call(
        "claim-release",
        worker_id=WORKER_ID,
        lease_seconds=600,
    ).get("release")
    if not release:
        return False
    request_id = str(release["id"])
    post = release.get("post")
    if not isinstance(post, dict):
        raise RuntimeError("Claimed release did not include its article.")
    print(f"Claimed release {request_id} for {post.get('slug')}")
    try:
        require_clean_publish_worktree()
        article, paths = render_article(post)
        validate_release(paths)
        deployed, result = git_release(paths, article["slug"])
        relative = sorted({str(path.relative_to(REPO_ROOT)) for path in paths})
        client.call(
            "complete-release",
            worker_id=WORKER_ID,
            request_id=request_id,
            post_id=str(post["id"]),
            rendered_files=relative,
            release_result=result,
            deployed=deployed,
        )
        print(f"{'Published' if deployed else 'Rendered'} {article['slug']} ({len(relative)} files)")
    except Exception as error:
        message = str(error)[:2000]
        try:
            client.call(
                "fail-release",
                worker_id=WORKER_ID,
                request_id=request_id,
                error=message,
            )
        except ControlPlaneError:
            pass
        print(f"Release {request_id} failed: {message}", file=sys.stderr)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one approved release.")
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    args = parser.parse_args()
    client = ControlPlaneClient()
    while True:
        processed = process_one(client)
        if args.once:
            return
        if not processed:
            time.sleep(max(args.poll_seconds, 1.0))


if __name__ == "__main__":
    main()
