# AEO Expert diagnostic service

This is the local, deterministic evidence layer used by the AEO Expert Hermes profile. It is deliberately separate from Hermes: Hermes can coordinate the work, but the service is responsible for the security boundary and for returning facts that the website is allowed to display.

## What exists now

- `GET /health` confirms that the local service is available.
- `GET /api/baseline` audits the source-controlled AEO Expert site files. It does **not** claim that the public domain has been crawled.
- `POST /api/skim/preview` validates a public URL, honours its `robots.txt`, fetches one permitted HTML page with redirect revalidation, and returns observable SEO, AEO and GEO evidence.

The service binds to `127.0.0.1` by default. It is not a public server and it does not invoke a model, Stripe, or a Hermes gateway.

## Safety rules enforced in code

- HTTP/HTTPS only; no credentials in URLs.
- DNS resolution before every request; loopback, private, link-local, multicast, reserved and unspecified addresses are blocked.
- Redirects are handled manually and every redirect target is revalidated.
- Target `robots.txt` is checked before the page fetch using `AEOExpertBot/1.0 (+https://aeoexpert.uk/bot)`.
- Maximum three successful preview scans per client IP in a rolling 24-hour window.
- No crawl body or customer query is persisted. A later production job store must prune any retained assets within 48 hours.

## Run locally

```sh
python3 services/aeo_diagnostic/server.py
```

The service listens only at `http://127.0.0.1:8000` unless explicitly given a different **loopback** host and port.

## Verify

```sh
python3 -m unittest discover -s services/aeo_diagnostic/tests -v
curl -sS http://127.0.0.1:8000/health
curl -sS http://127.0.0.1:8000/api/baseline
```

## What is intentionally not connected yet

- A public API route or reverse proxy
- SQLite job/evidence storage
- Docker scan sandbox
- Stripe checkout and report delivery
- ChatGPT, Google AI Overviews, Perplexity or Claude adapters

Those require separate live credentials, a production server, and evidence/terms-of-service decisions. The homepage must continue to label the current visual scorecard as illustrative until a verified baseline has been wired in.
