import asyncio
import hashlib
import re
from dataclasses import dataclass
from typing import List, Set, Optional
from urllib.parse import urljoin, urldefrag, urlparse

import httpx
from selectolax.parser import HTMLParser
import trafilatura
import pysbd

from app.schemas import CrawlRequest, Chunk

DENY_PHRASES = (
    "Dövlət qurumları . gov.az domeni",
)


def same_host(u: str, v: str) -> bool:
    pu, pv = urlparse(u), urlparse(v)
    return (pu.scheme in ("http", "https")
            and pv.scheme in ("http", "https")
            and pu.netloc.lower() == pv.netloc.lower())


def normalize_link(base: str, href: str) -> Optional[str]:
    if not href:
        return None
    abs_url = urljoin(base, href)
    abs_url, _ = urldefrag(abs_url)
    p = urlparse(abs_url)
    if p.scheme not in ("http", "https"):
        return None
    return abs_url


def extract_links(html: str, base_url: str) -> Set[str]:
    links: Set[str] = set()
    tree = HTMLParser(html)
    for a in tree.tags("a"):
        href = a.attrs.get("href")
        u = normalize_link(base_url, href) if href else None
        if u:
            links.add(u)
    return links


def extract_title_with_selectolax(html: str) -> Optional[str]:
    try:
        tree = HTMLParser(html)
        t = tree.css_first("title")
        if t and t.text():
            title = t.text().strip()
            if title:
                return title
        h1 = tree.css_first("h1")
        if h1 and h1.text():
            title = h1.text().strip()
            if title:
                return title
    except Exception:
        pass
    return None


def extract_visible_text_with_selectolax(html: str) -> str:
    try:
        tree = HTMLParser(html)
        for tag in ("script", "style", "noscript", "nav", "header", "footer", "form", "aside"):
            for n in tree.tags(tag):
                n.decompose()
        candidates = []
        for sel in ("main", "[role=main]", "article", ".content", ".page-content", ".article-content"):
            node = tree.css_first(sel)
            if node:
                candidates.append(node)
        if not candidates:
            node = tree.body or tree
            candidates = [node]
        best_text = ""
        best_len = 0
        for node in candidates:
            parts = []
            for p in node.css("p, li, h1, h2, h3"):
                t = p.text(separator=" ", strip=True)
                if t:
                    parts.append(t)
            text = "\n".join(parts).strip()
            if len(text) > best_len:
                best_text = text
                best_len = len(text)
        return best_text
    except Exception:
        return ""


def extract_main_text_and_title(html: str) -> dict:
    text = trafilatura.extract(html) or ""
    if len(text) < 400:
        alt = extract_visible_text_with_selectolax(html)
        if len(alt) > len(text):
            text = alt
    tnorm = text.replace("\u00a0", " ").strip()
    for phrase in DENY_PHRASES:
        if phrase in tnorm and len(tnorm) < 1200:
            tnorm = ""
    title = extract_title_with_selectolax(html)
    return {"title": title, "text": tnorm if tnorm else None}


def split_sentences(text: str, lang: str) -> List[str]:
    if not text:
        return []
    supported = {"en", "ru", "de", "es", "fr", "it", "pt", "pl", "el", "ja", "ko", "zh"}
    seg_lang = lang if lang in supported else "en"
    try:
        seg = pysbd.Segmenter(language=seg_lang, clean=True)
        sents = seg.segment(text)
    except Exception:
        sents = re.split(r"(?<=[\.!?…])\s+(?=[^\s])", text)
    return [s.strip() for s in sents if s and s.strip()]


def chunk_by_sentences(sentences: List[str], chunk_size: int, chunk_overlap: int) -> List[str]:
    chunks: List[str] = []
    cur: List[str] = []
    cur_len = 0
    for s in sentences:
        s_len = len(s)
        if cur and (cur_len + 1 + s_len) > chunk_size:
            chunks.append(" ".join(cur))
            if chunk_overlap > 0:
                overlap_chars = 0
                tail: List[str] = []
                for sent in reversed(cur):
                    add = (1 if tail else 0) + len(sent)
                    if overlap_chars + add > chunk_overlap:
                        break
                    tail.insert(0, sent)
                    overlap_chars += add
                cur = tail
                cur_len = sum(len(x) for x in cur) + (len(cur) - 1 if cur else 0)
            else:
                cur = []
                cur_len = 0
        if cur_len == 0:
            cur = [s]
            cur_len = s_len
        else:
            cur.append(s)
            cur_len += 1 + s_len
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def hash_text(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


@dataclass
class QueueItem:
    url: str
    depth: int


async def crawl(req: CrawlRequest) -> List[Chunk]:
    start = str(req.url)
    visited: Set[str] = set()
    to_visit: asyncio.Queue[QueueItem] = asyncio.Queue()
    await to_visit.put(QueueItem(start, 0))
    chunks: List[Chunk] = []
    pages_fetched = 0
    order_counter = 0
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; MinimalCrawler/1.0)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru,kk,en;q=0.5",
    }
    timeout = httpx.Timeout(20.0, connect=10.0)
    async with httpx.AsyncClient(follow_redirects=True, headers=headers, timeout=timeout) as client:
        while not to_visit.empty():
            item = await to_visit.get()
            if item.url in visited:
                continue
            visited.add(item.url)
            if pages_fetched >= req.pages:
                break
            try:
                r = await client.get(item.url)
                ctype = r.headers.get("content-type", "")
                if r.status_code != 200 or ("html" not in ctype):
                    continue
                html = r.text
            except Exception:
                continue
            pages_fetched += 1
            meta = extract_main_text_and_title(html)
            text = (meta.get("text") or "").strip()
            title = meta.get("title")
            if text:
                sents = split_sentences(text, req.lang)
                pieces = chunk_by_sentences(sents, req.chunk_size, req.chunk_overlap)
                for piece in pieces:
                    chunk_id = f"{hash_text(item.url)[:8]}-{hash_text(piece)[:8]}"
                    chunks.append(Chunk(
                        chunk_id=chunk_id,
                        source_url=item.url,
                        title=title,
                        text=piece,
                        order=order_counter
                    ))
                    order_counter += 1
            if item.depth < req.depth:
                links = extract_links(html, item.url)
                next_links = [u for u in links if same_host(start, u)]
                for u in next_links:
                    if u not in visited:
                        await to_visit.put(QueueItem(u, item.depth + 1))
            await asyncio.sleep(0.05)
    return chunks
