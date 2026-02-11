import hashlib
import logging
import time
from collections import defaultdict
from contextlib import asynccontextmanager

from cachetools import TTLCache
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.analyzer import analyze_with_llm
from app.config import CACHE_TTL, RATE_LIMIT_PER_HOUR
from app.models import ScanRequest, ScanResponse
from app.scraper import crawl_website
from app.url_utils import normalize_url, validate_url

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# In-memory caches
result_cache: TTLCache = TTLCache(maxsize=100, ttl=CACHE_TTL)
rate_limit_store: dict[str, list[float]] = defaultdict(list)


def check_rate_limit(client_ip: str) -> bool:
    """Check if client IP is within rate limit. Returns True if allowed."""
    now = time.time()
    hour_ago = now - 3600
    # Clean old entries
    rate_limit_store[client_ip] = [
        t for t in rate_limit_store[client_ip] if t > hour_ago
    ]
    if len(rate_limit_store[client_ip]) >= RATE_LIMIT_PER_HOUR:
        return False
    rate_limit_store[client_ip].append(now)
    return True


def get_cache_key(url: str, focus: list[str]) -> str:
    """Generate a cache key for a scan request."""
    raw = f"{url}|{'|'.join(sorted(focus))}"
    return hashlib.sha256(raw.encode()).hexdigest()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Website Change Monitor starting up")
    yield
    logger.info("Website Change Monitor shutting down")


app = FastAPI(
    title="Website Change Monitor",
    description="Analyze websites for recent changes using LLM",
    version="1.0.0",
    lifespan=lifespan,
)

# Serve static files
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def root():
    return FileResponse("static/index.html")


@app.post("/api/scan", response_model=ScanResponse)
async def scan_website(request: Request, scan_request: ScanRequest):
    """Scan a website for recent changes."""
    client_ip = request.client.host

    # Rate limiting
    if not check_rate_limit(client_ip):
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Maximum {RATE_LIMIT_PER_HOUR} scans per hour.",
        )

    # Normalize and validate URL
    url = normalize_url(scan_request.url)
    is_valid, error_msg = validate_url(url)
    if not is_valid:
        return ScanResponse(status="error", error=error_msg)

    # Check cache
    cache_key = get_cache_key(url, scan_request.focus)
    if cache_key in result_cache:
        logger.info(f"Cache hit for {url}")
        cached_result = result_cache[cache_key]
        return ScanResponse(status="cached", result=cached_result)

    try:
        # Crawl the website
        logger.info(f"Starting crawl for {url}")
        pages = await crawl_website(url)
        logger.info(f"Crawled {len(pages)} pages from {url}")

        if not pages:
            return ScanResponse(
                status="error",
                error="Could not access any pages on this website. The site may be unreachable, block automated access, or require JavaScript rendering.",
            )

        # Analyze with LLM
        logger.info(f"Starting LLM analysis for {url}")
        result = await analyze_with_llm(url, pages, scan_request.focus)
        logger.info(f"Analysis complete for {url}")

        # Cache the result
        result_cache[cache_key] = result

        return ScanResponse(status="success", result=result)

    except Exception as e:
        logger.exception(f"Scan failed for {url}")
        error_message = str(e)
        if "api_key" in error_message.lower() or "authentication" in error_message.lower():
            error_message = "LLM API authentication failed. Please check the API key configuration."
        elif "rate_limit" in error_message.lower() or "429" in error_message:
            error_message = "LLM API rate limit exceeded. Please try again later."
        elif "timeout" in error_message.lower():
            error_message = "The request timed out. The website may be slow or unresponsive."
        return ScanResponse(status="error", error=error_message)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "cache_size": len(result_cache)}
