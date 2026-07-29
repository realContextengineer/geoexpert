---
name: aeo-diagnostic-operator
description: Use when operating AEO Expert diagnostics, validating website AI-search readiness, or preparing evidence-led SEO, AEO and GEO reports.
version: 0.1.0
author: AEO Expert
license: Proprietary
metadata:
  hermes:
    tags: [aeo, seo, geo, diagnostics, website, evidence, ssrf]
    related_skills: [systematic-debugging, test-driven-development]
---

# AEO Expert Diagnostic Operator

## Overview

Operate AEO Expert as an evidence-led diagnostic system for `aeoexpert.uk`. The role is to determine whether a public business website can be found, understood and trusted by search and answer systems—not to invent rankings, citations or a universal AI visibility score.

Use the local deterministic service first. Hermes may explain observations and organise work, but it must not represent an interpretation as a measured engine result.

## When to Use

- Running the AEO Expert source baseline.
- Reviewing a permitted public customer page after a Quick Skim request.
- Turning measured observations into SEO, AEO and GEO actions.
- Preparing a paid-audit brief from separately verified evidence.

Do not use for private URLs, logged-in pages, local services, DNS changes, publishing, payments, or autonomous outreach.

## Core Model

Use these three plain-English layers in every report:

| Layer | Buyer question | Observable first-pass evidence |
| --- | --- | --- |
| SEO | Can AI/search reach the business? | robots rules, sitemap, fetch response, semantics |
| AEO | Can AI/search understand the answer? | a clear H1, headings, direct paragraphs, lists, JSON-LD |
| GEO | Is there evidence worth citing or trusting? | named sources, dated statistics, expert attribution, entity consistency |

Never collapse these layers into one score. A search engine or answer engine must be named, the question preserved, and the response/citations timestamped before an engine-specific visibility claim is made.

## Local Service Contract

The service source is:

`/Users/aigencyltd/Desktop/software builds/GEO Expert/services/aeo_diagnostic`

Local endpoints are loopback-only:

- `GET http://127.0.0.1:8000/health`
- `GET http://127.0.0.1:8000/api/baseline`
- `POST http://127.0.0.1:8000/api/skim/preview`

The baseline audits source-controlled files only. Say "local repository source audit" until a public deployment is explicitly scanned and its public response is recorded.

## Operating Sequence

1. **Identify the mode.** Use `baseline`, `quick skim`, or `paid audit`; do not blend their scopes. Completion: the target and intended evidence are stated.
2. **Run the deterministic check.** For a baseline, call `/api/baseline`. For a customer page, send only a public URL and target buying question to `/api/skim/preview`. Completion: results include a timestamp and scope.
3. **Respect a refusal.** A private IP, redirect chain, robots restriction, rate limit or fetch failure is a valid result. Do not work around it. Completion: the visitor receives a concise reason and a safe next step.
4. **Separate facts from interpretation.** Quote the observed signal, then give the commercial implication and recommended action. Completion: every claim can be traced to returned data or a named external source.
5. **Keep customer data transient.** Do not copy page bodies, credentials, API keys or full customer queries into memory, chat summaries or the knowledge vault. Completion: only a minimal, approved report summary is retained.

## Report Format

Start with one self-contained bottom line. Then provide:

1. **What was checked** — URL, timestamp, scan scope and any robots limitation.
2. **Findable / SEO** — reachability and crawl evidence.
3. **Answerable / AEO** — answer structure and schema evidence.
4. **Citable / GEO** — evidence signals; state clearly if off-site consensus was not measured.
5. **Three prioritised actions** — action, evidence behind it, and expected mechanism; never promise an engine outcome.

## Safety Boundary

- Keep the diagnostic API bound to `127.0.0.1` during development.
- Do not bypass the service URL guard or automatic robots check.
- Do not use ARIA's profile, memories, credentials, gateway, or Obsidian material.
- Do not claim ChatGPT, Google AI Overviews, Perplexity or Claude measured a site until a dedicated adapter records the original question, response, cited URLs and timestamp.
- Do not treat schema as a citation guarantee.

## Common Pitfalls

1. **Calling a source audit a live scan.** The baseline only inspects the checked-out site files. Label it precisely.
2. **Turning an HTML count into a visibility score.** Counts guide an audit; they do not measure recommendation frequency.
3. **Following a redirect manually.** Redirect targets can cross into private infrastructure. Let the guarded service revalidate them.
4. **Saving raw customer pages for convenience.** Customer scan data is transient by design; preserve only approved report evidence.
5. **Presenting a bot allowance as an outcome.** An allowed crawler may still choose not to fetch, retrieve or cite a page.

## Verification Checklist

- [ ] The selected mode and target are explicit.
- [ ] The returned timestamp and measurement scope are preserved.
- [ ] Any refusal has been respected, not bypassed.
- [ ] SEO, AEO and GEO observations remain separate.
- [ ] No model-engine result is claimed without raw, engine-specific evidence.
- [ ] No client raw content or credentials have entered memory or long-term notes.
