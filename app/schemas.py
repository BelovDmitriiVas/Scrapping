from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field, HttpUrl


class CrawlRequest(BaseModel):
    url: HttpUrl
    pages: int = Field(..., ge=1)
    depth: int = Field(..., ge=0)
    lang: str = Field(default="en")
    chunk_size: int = Field(default=4000, ge=200)
    chunk_overlap: int = Field(default=150, ge=0, lt=10000)


class Chunk(BaseModel):
    chunk_id: str
    source_url: HttpUrl
    title: Optional[str] = None
    text: str
    order: int


class CrawlResponse(BaseModel):
    status: str
    chunks: List[Chunk]
    errors: List[dict] = Field(default_factory=list)
