from __future__ import annotations

from typing import List
from fastapi import APIRouter, Depends, HTTPException

from app.schemas import CrawlRequest, CrawlResponse, Chunk
from app.logic.crawler import crawl
from app.logic.auth.api_key_authentication import api_key_auth

router = APIRouter(
   dependencies=[Depends(api_key_auth)]
)


@router.post("/crawl", response_model=CrawlResponse)
async def crawl_endpoint(request: CrawlRequest) -> CrawlResponse:
    if request.chunk_overlap >= request.chunk_size:
        raise HTTPException(status_code=400, detail="chunk_overlap must be < chunk_size")
    try:
        result: List[Chunk] = await crawl(request)
        return CrawlResponse(status="done", chunks=result, errors=[])
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/health")
async def health_check():
    return {"status": "ok", "message": "Generator service is running."}
