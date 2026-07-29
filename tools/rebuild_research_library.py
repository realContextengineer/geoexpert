#!/usr/bin/env python3
"""Download a verified first-pass AEO/Hermes research library.

The downloader is deliberately deterministic: one URL, one canonical slug,
one metadata record, and no model-driven retries or duplicate filenames.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEST = Path("/Users/aigencyltd/Documents/Obsidian Vault/AEO Expert/01 Inbox - Unreviewed/Downloaded Sources")
DEST.mkdir(parents=True, exist_ok=True)

SOURCES = [
    ("GEO: Generative Engine Optimization", "https://arxiv.org/pdf/2311.09735", "paper"),
    ("Think Before Writing: Feature-Level Multi-Objective Optimization for Generative Citation Visibility", "https://aclanthology.org/2026.acl-long.929.pdf", "paper"),
    ("What Gets Cited: Competitive GEO in AI Answer Engines", "https://arxiv.org/pdf/2605.25517", "paper"),
    ("Designing Agent-Ready Websites for AI Web Agents", "https://arxiv.org/pdf/2607.12056", "paper"),
    ("Channel Fracture: Cross-Boundary Silent Delivery Reliability Failures", "https://arxiv.org/pdf/2606.04896", "paper"),
    ("Optimizing Visibility in Generative Engines: A Critical Survey of GEO", "https://arxiv.org/pdf/2607.14035", "paper"),
    ("GEO-Style Poisoning: Robust Evidence Aggregation for Fact Verification", "https://arxiv.org/pdf/2607.20730", "paper"),
    ("Answer Engine Optimization (AEO) - Similarweb", "https://www.similarweb.com/blog/marketing/geo/answer-engine-optimization/", "web"),
    ("AEO Vs. SEO: Best Strategies For 2026 - Yotpo", "https://www.yotpo.com/blog/aeo-vs-seo-strategy/", "web"),
    ("How To Optimize For Perplexity AI - Yotpo", "https://www.yotpo.com/blog/how-to-optimize-for-perplexity/", "web"),
    ("AEO and the RAG Revolution - Brand Aware", "https://brandaware.app/blog/aeo-rag-revolution", "web"),
    ("AEO vs GEO vs SEO - Snap", "https://snap.je/insights", "web"),
    ("GEO Is Not The New SEO - Forbes", "https://www.forbes.com/councils/forbescommunicationscouncil/2026/04/08/geo-is-not-the-new-seo-it-is-a-different-game-entirely/", "web"),
    ("GEO Metrics: What KPIs Matter - Discovered Labs", "https://discoveredlabs.com/blog/geo-metrics-what-kpis-matter-how-to-track-them-2026", "web"),
    ("How to Optimize Content for AI Search Engines - Ahrefs", "https://ahrefs.com/academy/aeo-course/lesson-3-1", "web"),
    ("How to Optimize Content for Google's AI Overviews - Conductor", "https://www.conductor.com/academy/optimization-strategies-google-ai-overviews/", "web"),
    ("SEO and GEO: A Practical Guide for 2026 - Sitefinity", "https://www.progress.com/blogs/seo-and-geo-guide", "web"),
    ("Perplexity AI Optimization - First Page Sage", "https://firstpagesage.com/seo-blog/perplexity-ai-optimization-ranking-factors-and-strategy/", "web"),
    ("What is Generative Engine Optimization? - Jasper", "https://www.jasper.ai/blog/geo-aeo", "web"),
    ("Google AI Overviews CTR shows early signs of recovery - Search Engine Land", "https://searchengineland.com/google-ai-overviews-ctr-recovery-study-475566", "web"),
    ("Hermes Agent - Nous Research", "https://github.com/NousResearch/hermes-agent", "web"),
    ("Hermes Agent Documentation", "https://hermes-agent.nousresearch.com/", "web"),
    ("Hermes Agent Installation", "https://hermes-agent.nousresearch.com/docs/getting-started/installation", "web"),
    ("Hermes Agent Quickstart", "https://hermes-agent.nousresearch.com/docs/getting-started/quickstart/", "web"),
    ("Hermes Agent Configuration", "https://hermes-agent.nousresearch.com/docs/user-guide/configuration/", "web"),
    ("Hermes Agent Home Assistant Messaging", "https://hermes-agent.nousresearch.com/docs/user-guide/messaging/homeassistant/", "web"),
    ("How to Run Local AI Models with Hermes Agent - Unsloth", "https://docs.unsloth.ai/new/how-to-run-hermes-agent-locally", "web"),
    ("What are you USE CASES for Hermes Agent? - Reddit", "https://www.reddit.com/r/hermesagent/", "web"),
    ("NousResearch/hermes-agent - GitHub", "https://github.com/NousResearch/hermes-agent", "web"),
    ("AEO Expert GitHub", "https://github.com/realContextengineer/geoexpert", "web"),
    ("Generative engine optimization - Wikipedia", "https://en.wikipedia.org/wiki/Generative_engine_optimization", "web"),
    ("Dive into Claude Code: The Design Space of Today's and Future AI Agent Systems", "https://arxiv.org/pdf/2604.14228", "paper"),
    ("Schema Markup for AEO: A Practical Guide for 2026 - MO Agency", "https://www.mo.agency/blog/schema-markup-for-aeo", "web"),
    ("Building Hermes Agent: A Layered Memory System for Personal AI Agents", "https://dev.to/fareza777/building-hermes-agent-a-layered-memory-system-for-personal-ai-agents-4goh", "web"),
    ("How AI Answer Engines Decide Which Sources to Cite - AuthorityTech", "https://authoritytech.io/curated/how-ai-answer-engines-choose-sources-to-cite-2026", "web"),
    ("SEO, GEO, AEO, and AIO: The Four Layers of Search Visibility in 2026", "https://wildcoffeemarketing.com/seo-geo-aeo-and-aio-the-four-layers-of-search-visibility-in-2026/", "web"),
    ("Optimizing for the Artificial Intelligence Driven Search Era - IJSREM", "https://ijsrem.com/download/optimizing-for-the-artificial-intelligence-driven-search-era-an-integrated-framework-for-search-engine-optimization-generative-engine-optimization-and-answer-engine-optimization/", "web"),
]

def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[: ninety] if False else re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:90]

def html_to_markdown(raw: str) -> str:
    raw = re.sub(r"(?is)<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>", "", raw)
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</(p|div|section|article|li|h[1-6]|tr)>", "\n", raw)
    raw = re.sub(r"(?i)<h([1-6])[^>]*>(.*?)</h\1>", lambda m: "\n" + "#" * int(m.group(1)) + " " + m.group(2) + "\n", raw)
    raw = re.sub(r"(?i)<li[^>]*>", "\n- ", raw)
    text = re.sub(r"<[^>]+>", " ", raw)
    text = unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"

def fetch(url: str) -> tuple[int, str, bytes]:
    req = Request(url, headers={"User-Agent": "AEOExpertResearchBot/1.0 (+https://aeoexpert.uk/)"})
    with urlopen(req, timeout=30) as response:
        return response.status, response.headers.get_content_type(), response.read()

results = []
seen_hashes: dict[str, str] = {}
for title, url, kind in SOURCES:
    base = slug(title)
    record = {"title": title, "source_url": url, "kind": kind, "downloaded_at": datetime.now(timezone.utc).isoformat(), "status": "failed"}
    try:
        status, content_type, body = fetch(url)
        digest = hashlib.sha256(body).hexdigest()
        record.update({"http_status": status, "content_type": content_type, "sha256": digest, "bytes": len(body)})
        if digest in seen_hashes:
            record.update({"status": "duplicate", "duplicate_of": seen_hashes[digest]})
        else:
            if content_type == "application/pdf" or body[:4] == b"%PDF":
                target = DEST / f"{base}.pdf"
                target.write_bytes(body)
                record.update({"status": "downloaded", "path": str(target), "format": "pdf"})
            else:
                target = DEST / f"{base}.md"
                target.write_text(f"# {title}\n\nSource: {url}\n\n" + html_to_markdown(body.decode("utf-8", "replace")), encoding="utf-8")
                record.update({"status": "downloaded", "path": str(target), "format": "markdown"})
            seen_hashes[digest] = str(target)
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        record["error"] = str(exc)
    results.append(record)
    time.sleep(0.5)

(DEST / "research-download-manifest.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
summary = ["# AEO Expert research download manifest", "", f"Run: {datetime.now(timezone.utc).isoformat()}", "", "This manifest records deterministic downloads. It does not claim that every NotebookLM title is a peer-reviewed paper.", ""]
for i, record in enumerate(results, 1):
    summary.append(f"{i}. **{record['title']}** — `{record['status']}` — {record.get('format', record.get('error', ''))} — {record['source_url']}")
(DEST / "RESEARCH_LIBRARY_INDEX.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
print(json.dumps({"total": len(results), "downloaded": sum(r["status"] == "downloaded" for r in results), "duplicates": sum(r["status"] == "duplicate" for r in results), "failed": sum(r["status"] == "failed" for r in results)}, indent=2))
