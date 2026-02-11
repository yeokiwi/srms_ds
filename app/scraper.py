import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import (
    CRAWL_DEPTH,
    MAX_CONTENT_LENGTH,
    MAX_PAGES,
    REQUEST_DELAY,
    REQUEST_TIMEOUT,
)
from app.models import CrawledPage

logger = logging.getLogger(__name__)

# Common subpages to check for recent changes
PRIORITY_PATHS = [
    "/",
    "/blog",
    "/news",
    "/announcements",
    "/updates",
    "/changelog",
    "/whats-new",
    "/pricing",
    "/terms",
    "/tos",
    "/privacy",
    "/policy",
    "/about",
    "/press",
    "/release-notes",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; WebChangeMonitor/1.0; "
        "+https://github.com/website-change-monitor)"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

DATE_PATTERNS = [
    # ISO dates
    r"\b(\d{4}-\d{2}-\d{2})\b",
    # US format
    r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4})\b",
    # Short month
    r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},?\s+\d{4})\b",
    # DD Month YYYY
    r"\b(\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4})\b",
]


def extract_dates(text: str) -> list[str]:
    """Extract date strings from text."""
    dates = []
    for pattern in DATE_PATTERNS:
        matches = re.findall(pattern, text, re.IGNORECASE)
        dates.extend(matches)
    return list(set(dates))


def extract_main_content(html: str, url: str) -> CrawledPage:
    """Extract main content from HTML, stripping boilerplate."""
    soup = BeautifulSoup(html, "lxml")

    # Get title
    title = ""
    title_tag = soup.find("title")
    if title_tag:
        title = title_tag.get_text(strip=True)

    # Get meta description
    meta_desc = ""
    meta_tag = soup.find("meta", attrs={"name": "description"})
    if meta_tag:
        meta_desc = meta_tag.get("content", "")
    # Try OG description as fallback
    if not meta_desc:
        og_tag = soup.find("meta", attrs={"property": "og:description"})
        if og_tag:
            meta_desc = og_tag.get("content", "")

    # Remove unwanted elements
    for tag in soup.find_all(
        ["nav", "header", "footer", "script", "style", "noscript", "iframe", "svg"]
    ):
        tag.decompose()

    # Remove elements commonly used for navigation/ads
    for selector in [
        "[role='navigation']",
        "[role='banner']",
        "[role='contentinfo']",
        ".nav",
        ".navbar",
        ".footer",
        ".sidebar",
        ".advertisement",
        ".ad",
        "#cookie-banner",
        "#cookie-consent",
    ]:
        for el in soup.select(selector):
            el.decompose()

    # Try to find main content area
    main_content = (
        soup.find("main")
        or soup.find("article")
        or soup.find("[role='main']")
        or soup.find(id="content")
        or soup.find(id="main-content")
        or soup.find(class_="content")
    )

    if main_content:
        text = main_content.get_text(separator="\n", strip=True)
    else:
        body = soup.find("body")
        text = body.get_text(separator="\n", strip=True) if body else soup.get_text(separator="\n", strip=True)

    # Clean up excessive whitespace
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = "\n".join(lines)

    # Truncate for LLM token limits
    if len(text) > MAX_CONTENT_LENGTH:
        text = text[:MAX_CONTENT_LENGTH] + "\n[Content truncated]"

    dates = extract_dates(text)

    return CrawledPage(
        url=url,
        title=title,
        meta_description=meta_desc,
        content=text,
        dates_found=dates,
    )


def find_rss_feeds(html: str, base_url: str) -> list[str]:
    """Find RSS/Atom feed URLs from HTML link tags."""
    soup = BeautifulSoup(html, "lxml")
    feeds = []
    for link in soup.find_all("link", rel="alternate"):
        link_type = link.get("type", "")
        if "rss" in link_type or "atom" in link_type:
            href = link.get("href", "")
            if href:
                feeds.append(urljoin(base_url, href))
    return feeds


def find_links(html: str, base_url: str, same_domain: bool = True) -> list[str]:
    """Extract links from HTML, optionally filtering to same domain."""
    soup = BeautifulSoup(html, "lxml")
    base_domain = urlparse(base_url).netloc
    links = set()
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        full_url = urljoin(base_url, href)
        parsed = urlparse(full_url)
        # Only http(s), same domain, no fragments
        if parsed.scheme in ("http", "https"):
            clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
            if clean_url.endswith("/"):
                clean_url = clean_url[:-1] if len(parsed.path) > 1 else clean_url
            if same_domain and parsed.netloc != base_domain:
                continue
            links.add(clean_url)
    return list(links)


async def parse_sitemap(client: httpx.AsyncClient, base_url: str) -> list[str]:
    """Parse sitemap.xml to find recently modified pages."""
    sitemap_url = urljoin(base_url, "/sitemap.xml")
    try:
        resp = await client.get(sitemap_url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.text)
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

        thirty_days_ago = datetime.now() - timedelta(days=30)
        recent_urls = []

        # Handle sitemap index
        for sitemap in root.findall("sm:sitemap", ns):
            loc = sitemap.find("sm:loc", ns)
            if loc is not None:
                # Recursively parse sub-sitemaps (just one level)
                try:
                    sub_resp = await client.get(
                        loc.text, timeout=REQUEST_TIMEOUT, follow_redirects=True
                    )
                    if sub_resp.status_code == 200:
                        sub_root = ET.fromstring(sub_resp.text)
                        for url_el in sub_root.findall("sm:url", ns):
                            loc_el = url_el.find("sm:loc", ns)
                            lastmod_el = url_el.find("sm:lastmod", ns)
                            if loc_el is not None and lastmod_el is not None:
                                try:
                                    mod_date = datetime.fromisoformat(
                                        lastmod_el.text.split("T")[0]
                                    )
                                    if mod_date >= thirty_days_ago:
                                        recent_urls.append(loc_el.text)
                                except (ValueError, AttributeError):
                                    pass
                except Exception:
                    pass

        # Handle regular sitemap URLs
        for url_el in root.findall("sm:url", ns):
            loc = url_el.find("sm:loc", ns)
            lastmod = url_el.find("sm:lastmod", ns)
            if loc is not None:
                if lastmod is not None:
                    try:
                        mod_date = datetime.fromisoformat(lastmod.text.split("T")[0])
                        if mod_date >= thirty_days_ago:
                            recent_urls.append(loc.text)
                    except (ValueError, AttributeError):
                        recent_urls.append(loc.text)
                # If no lastmod, we skip — we only want recently modified pages

        return recent_urls[:15]  # Limit sitemap-sourced URLs
    except Exception as e:
        logger.debug(f"Sitemap parsing failed for {base_url}: {e}")
        return []


async def parse_rss_feed(client: httpx.AsyncClient, feed_url: str) -> list[CrawledPage]:
    """Parse RSS/Atom feed and return recent entries as CrawledPages."""
    pages = []
    try:
        resp = await client.get(feed_url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        if resp.status_code != 200:
            return []

        root = ET.fromstring(resp.text)

        # RSS 2.0
        for item in root.findall(".//item")[:10]:
            title_el = item.find("title")
            link_el = item.find("link")
            desc_el = item.find("description")
            pub_date_el = item.find("pubDate")

            title = title_el.text if title_el is not None and title_el.text else ""
            link = link_el.text if link_el is not None and link_el.text else ""
            desc = desc_el.text if desc_el is not None and desc_el.text else ""
            dates = []
            if pub_date_el is not None and pub_date_el.text:
                dates.append(pub_date_el.text)

            # Strip HTML from description
            if desc:
                desc = BeautifulSoup(desc, "lxml").get_text(separator="\n", strip=True)

            pages.append(
                CrawledPage(
                    url=link,
                    title=title,
                    content=f"{title}\n\n{desc}",
                    dates_found=dates + extract_dates(desc),
                    status_code=200,
                )
            )

        # Atom
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", ns)[:10]:
            title_el = entry.find("atom:title", ns)
            link_el = entry.find("atom:link", ns)
            content_el = entry.find("atom:content", ns) or entry.find(
                "atom:summary", ns
            )
            updated_el = entry.find("atom:updated", ns) or entry.find(
                "atom:published", ns
            )

            title = title_el.text if title_el is not None and title_el.text else ""
            link = link_el.get("href", "") if link_el is not None else ""
            content = ""
            if content_el is not None and content_el.text:
                content = BeautifulSoup(content_el.text, "lxml").get_text(
                    separator="\n", strip=True
                )
            dates = []
            if updated_el is not None and updated_el.text:
                dates.append(updated_el.text)

            pages.append(
                CrawledPage(
                    url=link,
                    title=title,
                    content=f"{title}\n\n{content}",
                    dates_found=dates + extract_dates(content),
                    status_code=200,
                )
            )

    except Exception as e:
        logger.debug(f"RSS feed parsing failed for {feed_url}: {e}")

    return pages


async def check_robots_txt(client: httpx.AsyncClient, base_url: str) -> set[str]:
    """Check robots.txt and return set of disallowed paths."""
    disallowed = set()
    robots_url = urljoin(base_url, "/robots.txt")
    try:
        resp = await client.get(robots_url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        if resp.status_code == 200:
            for line in resp.text.splitlines():
                line = line.strip()
                if line.lower().startswith("disallow:"):
                    path = line.split(":", 1)[1].strip()
                    if path:
                        disallowed.add(path)
    except Exception:
        pass
    return disallowed


def is_path_allowed(url: str, disallowed_paths: set[str]) -> bool:
    """Check if URL path is allowed by robots.txt."""
    parsed = urlparse(url)
    for path in disallowed_paths:
        if parsed.path.startswith(path):
            return False
    return True


async def fetch_page(
    client: httpx.AsyncClient, url: str
) -> CrawledPage:
    """Fetch a single page and extract content."""
    try:
        resp = await client.get(url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        if resp.status_code != 200:
            return CrawledPage(
                url=url,
                status_code=resp.status_code,
                error=f"HTTP {resp.status_code}",
            )

        content_type = resp.headers.get("content-type", "")
        if "text/html" not in content_type and "application/xhtml" not in content_type:
            return CrawledPage(
                url=url,
                status_code=resp.status_code,
                error=f"Non-HTML content type: {content_type}",
            )

        page = extract_main_content(resp.text, url)
        page.status_code = resp.status_code
        return page

    except httpx.TimeoutException:
        return CrawledPage(url=url, error="Request timed out")
    except Exception as e:
        return CrawledPage(url=url, error=str(e))


async def crawl_website(
    base_url: str,
    on_progress: callable = None,
) -> list[CrawledPage]:
    """
    Crawl a website starting from base_url. Returns list of CrawledPage objects.

    on_progress: optional async callback(message: str) for progress updates.
    """
    parsed_base = urlparse(base_url)
    base_domain = parsed_base.netloc
    base_origin = f"{parsed_base.scheme}://{parsed_base.netloc}"

    pages: list[CrawledPage] = []
    visited: set[str] = set()
    rss_pages: list[CrawledPage] = []

    async def report(msg: str):
        if on_progress:
            await on_progress(msg)

    async with httpx.AsyncClient(headers=HEADERS, verify=False) as client:
        # Check robots.txt
        await report("Checking robots.txt...")
        disallowed = await check_robots_txt(client, base_origin)

        # Build URL queue: priority paths first
        url_queue: list[tuple[str, int]] = []  # (url, depth)
        for path in PRIORITY_PATHS:
            full_url = urljoin(base_origin, path)
            if is_path_allowed(full_url, disallowed):
                url_queue.append((full_url, 0))

        # Check sitemap for recently modified pages
        await report("Checking sitemap.xml for recent changes...")
        sitemap_urls = await parse_sitemap(client, base_origin)
        for surl in sitemap_urls:
            if is_path_allowed(surl, disallowed):
                url_queue.append((surl, 1))

        # Fetch homepage first to find RSS feeds and discover links
        await report("Fetching homepage...")
        homepage = await fetch_page(client, base_url)
        if homepage.error is None:
            pages.append(homepage)
            visited.add(base_url)

            # Check for RSS feeds
            try:
                resp = await client.get(base_url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
                if resp.status_code == 200:
                    feeds = find_rss_feeds(resp.text, base_url)
                    for feed_url in feeds[:3]:
                        await report(f"Parsing RSS feed: {feed_url}")
                        rss_pages.extend(
                            await parse_rss_feed(client, feed_url)
                        )

                    # Discover additional links from homepage
                    discovered = find_links(resp.text, base_url, same_domain=True)
                    for link in discovered:
                        url_queue.append((link, 1))
            except Exception:
                pass

        # Crawl queued URLs
        for url, depth in url_queue:
            if len(pages) >= MAX_PAGES:
                break

            # Normalize URL
            normalized = url.rstrip("/") if urlparse(url).path != "/" else url
            if normalized in visited:
                continue
            # Also check with trailing slash
            if normalized + "/" in visited:
                continue

            parsed = urlparse(normalized)
            if parsed.netloc != base_domain:
                continue
            if depth > CRAWL_DEPTH:
                continue

            visited.add(normalized)
            await report(f"Crawling ({len(pages)}/{MAX_PAGES}): {normalized}")

            # Polite delay
            await asyncio.sleep(REQUEST_DELAY)

            page = await fetch_page(client, normalized)
            if page.error is None:
                pages.append(page)

                # If depth < max, discover more links
                if depth < CRAWL_DEPTH:
                    try:
                        resp = await client.get(
                            normalized, timeout=REQUEST_TIMEOUT, follow_redirects=True
                        )
                        if resp.status_code == 200 and "text/html" in resp.headers.get(
                            "content-type", ""
                        ):
                            new_links = find_links(resp.text, normalized, same_domain=True)
                            for link in new_links:
                                url_queue.append((link, depth + 1))
                    except Exception:
                        pass

    # Merge RSS feed entries (avoid duplicates by URL)
    page_urls = {p.url for p in pages}
    for rss_page in rss_pages:
        if rss_page.url and rss_page.url not in page_urls:
            pages.append(rss_page)
            page_urls.add(rss_page.url)

    await report(f"Crawling complete. Analyzed {len(pages)} pages.")
    return pages
