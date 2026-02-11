from pydantic import BaseModel, Field
from typing import Optional


class ScanRequest(BaseModel):
    url: str
    focus: list[str] = Field(
        default_factory=list,
        description="Optional focus areas: announcements, pricing, product, blog, policy",
    )


class Finding(BaseModel):
    title: str
    category: str
    confidence: str
    date_found: Optional[str] = None
    source_url: str
    description: str
    evidence: str


class ScanResult(BaseModel):
    website: str
    scan_date: str
    analysis_window: str
    summary: str
    findings: list[Finding] = Field(default_factory=list)
    pages_analyzed: int
    limitations: list[str] = Field(default_factory=list)


class ScanResponse(BaseModel):
    status: str  # "success", "error", "cached"
    result: Optional[ScanResult] = None
    error: Optional[str] = None


class CrawledPage(BaseModel):
    url: str
    title: str = ""
    meta_description: str = ""
    content: str = ""
    dates_found: list[str] = Field(default_factory=list)
    status_code: int = 0
    error: Optional[str] = None
