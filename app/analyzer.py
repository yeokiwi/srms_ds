import json
import logging
from datetime import datetime, timedelta

from openai import AsyncOpenAI

from app.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
from app.models import CrawledPage, ScanResult

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_TEMPLATE = """You are a website change analyst. You will receive extracted content from multiple pages
of a website. Your job is to identify what is new, changed, or updated in approximately
the last 30 days (since {thirty_days_ago}).

Instructions:
1. Analyze all provided page content for signs of recent activity.
2. Focus on: announcements, blog posts, news, product/feature updates, pricing changes,
   and policy/legal updates.
3. For each finding, assign a confidence level:
   - "Confirmed Recent": An explicit date within the last 30 days is visible.
   - "Likely Recent": Strong contextual clues suggest it is recent (e.g., "just launched",
     appears at top of a dated list, referenced in a recent sitemap entry).
   - "Possibly Recent": Weak or ambiguous evidence of recency.
4. Cite specific dates, quotes, or page context as evidence for each confidence assessment.
5. If you find nothing recent, say so clearly and explain why detection may have been limited.
6. Return your response as valid JSON matching the provided schema. Do not include any text
   outside the JSON object.

Today's date is: {today}
Analysis window: {thirty_days_ago} to {today}

IMPORTANT: The "category" field must be one of:
- "Announcements & News"
- "Product/Service Updates"
- "Pricing & Plan Changes"
- "Policy & Legal Updates"
- "Content & Resource Updates"

The "confidence" field must be one of:
- "Confirmed Recent"
- "Likely Recent"
- "Possibly Recent"

Return a JSON object with this exact schema:
{{
  "website": "<the website URL>",
  "scan_date": "{today}",
  "analysis_window": "Last 30 days ({thirty_days_ago} to {today})",
  "summary": "Brief 2-3 sentence overview of what was found.",
  "findings": [
    {{
      "title": "Short descriptive title",
      "category": "One of the categories above",
      "confidence": "One of the confidence levels above",
      "date_found": "YYYY-MM-DD or null",
      "source_url": "URL where this was found",
      "description": "2-4 sentence summary of the finding.",
      "evidence": "Quote or reference supporting the confidence level."
    }}
  ],
  "pages_analyzed": <number>,
  "limitations": ["List any limitations encountered during analysis."]
}}"""


def build_content_payload(pages: list[CrawledPage], focus: list[str] = None) -> str:
    """Build the content string to send to the LLM."""
    sections = []
    for i, page in enumerate(pages, 1):
        if page.error:
            continue
        if not page.content.strip():
            continue

        section = f"--- PAGE {i} ---\n"
        section += f"URL: {page.url}\n"
        if page.title:
            section += f"Title: {page.title}\n"
        if page.meta_description:
            section += f"Meta Description: {page.meta_description}\n"
        if page.dates_found:
            section += f"Dates found on page: {', '.join(page.dates_found[:10])}\n"
        section += f"\nContent:\n{page.content}\n"
        sections.append(section)

    payload = "\n\n".join(sections)

    if focus:
        focus_instruction = (
            f"\n\nUser has requested focus on these areas: {', '.join(focus)}. "
            "Prioritize findings in these categories but still report other significant changes."
        )
        payload += focus_instruction

    return payload


async def analyze_with_llm(
    website_url: str,
    pages: list[CrawledPage],
    focus: list[str] = None,
) -> ScanResult:
    """Send crawled content to LLM for analysis and return structured result."""
    today = datetime.now().strftime("%Y-%m-%d")
    thirty_days_ago = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
        today=today,
        thirty_days_ago=thirty_days_ago,
    )

    content_payload = build_content_payload(pages, focus)

    if not content_payload.strip():
        return ScanResult(
            website=website_url,
            scan_date=today,
            analysis_window=f"Last 30 days ({thirty_days_ago} to {today})",
            summary="No content could be extracted from the website. The site may require JavaScript rendering, be behind authentication, or block automated access.",
            findings=[],
            pages_analyzed=0,
            limitations=[
                "No page content could be extracted.",
                "The site may use JavaScript rendering that requires a headless browser.",
                "The site may block automated access.",
            ],
        )

    successful_pages = sum(1 for p in pages if not p.error and p.content.strip())

    client = AsyncOpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)

    # Truncate total payload to ~100k chars to stay within token limits
    max_payload = 100000
    if len(content_payload) > max_payload:
        content_payload = content_payload[:max_payload] + "\n\n[Content truncated due to length]"

    try:
        response = await client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": (
                        f"Analyze the following content from {website_url} and identify "
                        f"what has changed or been updated in the last 30 days.\n\n"
                        f"{content_payload}"
                    ),
                },
            ],
            temperature=0.2,
            max_tokens=4096,
        )

        raw_response = response.choices[0].message.content.strip()

        # Try to extract JSON from the response
        json_str = raw_response
        # Handle markdown code blocks
        if "```json" in json_str:
            json_str = json_str.split("```json")[1].split("```")[0].strip()
        elif "```" in json_str:
            json_str = json_str.split("```")[1].split("```")[0].strip()

        result_data = json.loads(json_str)

        # Ensure required fields
        result = ScanResult(
            website=result_data.get("website", website_url),
            scan_date=result_data.get("scan_date", today),
            analysis_window=result_data.get(
                "analysis_window",
                f"Last 30 days ({thirty_days_ago} to {today})",
            ),
            summary=result_data.get("summary", "Analysis complete."),
            findings=result_data.get("findings", []),
            pages_analyzed=result_data.get("pages_analyzed", successful_pages),
            limitations=result_data.get("limitations", []),
        )
        return result

    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse LLM response as JSON: {e}")
        logger.error(f"Raw response: {raw_response[:500]}")
        return ScanResult(
            website=website_url,
            scan_date=today,
            analysis_window=f"Last 30 days ({thirty_days_ago} to {today})",
            summary="The LLM analysis completed but returned an unparseable response. The raw analysis may contain useful information.",
            findings=[],
            pages_analyzed=successful_pages,
            limitations=[
                "LLM response could not be parsed as structured JSON.",
                f"Raw response preview: {raw_response[:300]}",
            ],
        )
    except Exception as e:
        logger.error(f"LLM analysis failed: {e}")
        raise
