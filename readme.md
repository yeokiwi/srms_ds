# Website Change Monitor

A web application that analyzes any website for recent changes and updates from the last 30 days using LLM-powered analysis combined with web scraping.

## Features

- **URL Input & Validation** — Enter any website URL with SSRF protection and format validation
- **Smart Crawling** — Prioritizes blogs, news, changelogs, pricing pages; parses sitemaps and RSS feeds
- **LLM Analysis** — Uses GPT-4o / Claude / any OpenAI-compatible API to identify recent changes
- **Confidence Levels** — Each finding is rated as Confirmed Recent, Likely Recent, or Possibly Recent
- **Category Filtering** — Filter by Announcements, Product Updates, Pricing, Policy, or Content changes
- **Result Caching** — Avoids redundant scans with configurable TTL
- **Rate Limiting** — Per-IP rate limiting to prevent abuse
- **JSON Export** — Download scan results as structured JSON

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env and set your LLM_API_KEY
```

### 3. Run the server

```bash
python run.py
```

The app will be available at `http://localhost:8000`.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `LLM_API_KEY` | — | API key for the LLM provider (required) |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Base URL for OpenAI-compatible API |
| `LLM_MODEL` | `gpt-4o` | Model name to use |
| `HOST` | `0.0.0.0` | Server bind address |
| `PORT` | `8000` | Server port |
| `RATE_LIMIT_PER_HOUR` | `10` | Max scans per IP per hour |
| `CACHE_TTL` | `3600` | Cache TTL in seconds |

## Architecture

```
app/
  main.py        — FastAPI server, routes, rate limiting, caching
  scraper.py     — Web crawling, content extraction, sitemap/RSS parsing
  analyzer.py    — LLM prompt construction and response parsing
  models.py      — Pydantic data models
  url_utils.py   — URL normalization, validation, SSRF protection
  config.py      — Configuration from environment variables
static/
  index.html     — Single-page application
  style.css      — Dark-themed UI styles
  app.js         — Frontend logic, filtering, export
```

## API

### POST /api/scan

Request:
```json
{
  "url": "example.com",
  "focus": ["announcements", "pricing"]
}
```

Response: Returns a `ScanResponse` with status, result (containing findings), or error.

### GET /api/health

Returns server health and cache status.
