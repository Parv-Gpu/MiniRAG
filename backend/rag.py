from __future__ import annotations

import io
import re
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import tiktoken
from flashrank import Ranker, RerankRequest
from google import genai
from google.genai import types
from groq import Groq
from pypdf import PdfReader
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from config import Settings, get_settings

# Approximate pricing estimates (USD per 1M tokens) for visibility only.
# Gemini embeddings free tier may be $0; paid standard rate ~$0.15 / 1M tokens.
# Groq llama-3.3-70b-versatile standard rate ~$0.59/M input, $0.79/M output.
GEMINI_EMBED_USD_PER_1M = 0.15
GROQ_INPUT_USD_PER_1M = 0.59
GROQ_OUTPUT_USD_PER_1M = 0.79

_RANKER_CACHE: dict[str, Ranker] = {}


@lru_cache(maxsize=1)
def _get_tokenizer():
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


@dataclass
class TextChunk:
    chunk_id: str
    doc_id: str
    source: str
    chunk_index: int
    total_chunks: int
    token_count: int
    text: str


def count_tokens(text: str) -> int:
    if not text:
        return 0
    tok = _get_tokenizer()
    if tok is not None:
        return len(tok.encode(text))
    return len(re.findall(r"\w+|[^\w\s]", text))


def extract_text_from_bytes(filename: str, content: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(content))
        pages: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(f"[Page {idx}]\n{page_text}")
        return "\n\n".join(pages)

    if lower.endswith((".txt", ".md", ".csv", ".json", ".log")):
        return content.decode("utf-8", errors="replace")

    raise ValueError(f"Unsupported file type for '{filename}'. Supported: .pdf, .txt, .md, .csv, .json")


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(
    text: str,
    source: str,
    chunk_size: int = 1000,
    chunk_overlap: int = 120,
    doc_id: str | None = None,
) -> list[TextChunk]:
    cleaned = clean_text(text)
    if not cleaned:
        return []

    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be >= 0 and < chunk_size")

    tok = _get_tokenizer()
    step = chunk_size - chunk_overlap
    doc_id = doc_id or str(uuid.uuid4())

    raw_chunks: list[tuple[str, int]] = []
    if tok is not None:
        tokens = tok.encode(cleaned)
        start = 0
        while start < len(tokens):
            end = min(start + chunk_size, len(tokens))
            window = tokens[start:end]
            decoded = tok.decode(window).strip()
            if decoded:
                raw_chunks.append((decoded, len(window)))
            if end >= len(tokens):
                break
            start += step
    else:
        # Fallback whitespace-preserving token splitting when tiktoken BPE cache is unavailable offline
        pieces = re.findall(r"\S+\s*", cleaned)
        start = 0
        while start < len(pieces):
            end = min(start + chunk_size, len(pieces))
            window = pieces[start:end]
            joined = "".join(window).strip()
            if joined:
                raw_chunks.append((joined, len(window)))
            if end >= len(pieces):
                break
            start += step

    total = len(raw_chunks)
    return [
        TextChunk(
            chunk_id=str(uuid.uuid4()),
            doc_id=doc_id,
            source=source,
            chunk_index=idx,
            total_chunks=total,
            token_count=tok_len,
            text=chunk_str,
        )
        for idx, (chunk_str, tok_len) in enumerate(raw_chunks, start=1)
    ]


def _get_gemini_client(settings: Settings) -> genai.Client:
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    return genai.Client(api_key=settings.gemini_api_key)


def _get_groq_client(settings: Settings) -> Groq:
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not configured")
    return Groq(api_key=settings.groq_api_key)


def _get_qdrant_client(settings: Settings) -> QdrantClient:
    if not settings.qdrant_url or not settings.qdrant_api_key:
        raise RuntimeError("QDRANT_URL and QDRANT_API_KEY must be configured in backend/.env")
    if "your-cluster-url" in settings.qdrant_url or "your_qdrant_api_key" in settings.qdrant_api_key:
        raise RuntimeError(
            "QDRANT_URL or QDRANT_API_KEY in backend/.env still has the placeholder value. "
            "Replace it with your real Qdrant Cloud cluster URL and API key, then restart the backend."
        )
    return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key)


def _get_ranker(model_name: str) -> Ranker:
    if model_name not in _RANKER_CACHE:
        _RANKER_CACHE[model_name] = Ranker(model_name=model_name)
    return _RANKER_CACHE[model_name]


def embed_texts(
    texts: list[str],
    settings: Settings,
    task_type: str = "RETRIEVAL_DOCUMENT",
    batch_size: int = 50,
) -> list[list[float]]:
    if not texts:
        return []
    client = _get_gemini_client(settings)
    vectors: list[list[float]] = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        response = client.models.embed_content(
            model=settings.gemini_embed_model,
            contents=batch,
            config=types.EmbedContentConfig(task_type=task_type),
        )
        for emb in response.embeddings:
            vectors.append(list(emb.values))

    return vectors


def ensure_collection(
    qdrant: QdrantClient,
    collection_name: str,
    vector_size: int,
    recreate: bool = False,
) -> None:
    exists = qdrant.collection_exists(collection_name=collection_name)
    if exists and recreate:
        qdrant.delete_collection(collection_name=collection_name)
        exists = False

    if not exists:
        qdrant.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )


def index_document(
    text: str,
    source: str,
    clear_existing: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    t0 = time.perf_counter()

    t_chunk_start = time.perf_counter()
    chunks = chunk_text(
        text=text,
        source=source,
        chunk_size=settings.chunk_size_tokens,
        chunk_overlap=settings.chunk_overlap_tokens,
    )
    chunk_ms = (time.perf_counter() - t_chunk_start) * 1000

    if not chunks:
        raise ValueError("No readable text found to index.")

    t_embed_start = time.perf_counter()
    vectors = embed_texts(
        [c.text for c in chunks],
        settings=settings,
        task_type="RETRIEVAL_DOCUMENT",
    )
    embed_ms = (time.perf_counter() - t_embed_start) * 1000

    t_qdrant_start = time.perf_counter()
    qdrant = _get_qdrant_client(settings)
    ensure_collection(
        qdrant=qdrant,
        collection_name=settings.qdrant_collection,
        vector_size=len(vectors[0]),
        recreate=clear_existing,
    )

    points = [
        PointStruct(
            id=chunk.chunk_id,
            vector=vec,
            payload={
                "doc_id": chunk.doc_id,
                "source": chunk.source,
                "chunk_index": chunk.chunk_index,
                "total_chunks": chunk.total_chunks,
                "token_count": chunk.token_count,
                "text": chunk.text,
            },
        )
        for chunk, vec in zip(chunks, vectors)
    ]

    for i in range(0, len(points), 100):
        qdrant.upsert(collection_name=settings.qdrant_collection, points=points[i : i + 100])
    qdrant_ms = (time.perf_counter() - t_qdrant_start) * 1000

    total_tokens = sum(c.token_count for c in chunks)
    estimated_cost_usd = (total_tokens / 1_000_000) * GEMINI_EMBED_USD_PER_1M
    total_ms = (time.perf_counter() - t0) * 1000

    return {
        "status": "indexed",
        "source": source,
        "doc_id": chunks[0].doc_id,
        "chunks_created": len(chunks),
        "total_tokens": total_tokens,
        "chunk_size_tokens": settings.chunk_size_tokens,
        "chunk_overlap_tokens": settings.chunk_overlap_tokens,
        "collection": settings.qdrant_collection,
        "cleared_existing": clear_existing,
        "timing_ms": {
            "chunk_ms": round(chunk_ms, 2),
            "embed_ms": round(embed_ms, 2),
            "qdrant_ms": round(qdrant_ms, 2),
            "total_ms": round(total_ms, 2),
        },
        "estimated_cost_usd": round(estimated_cost_usd, 6),
    }


def retrieve_and_rerank(
    question: str,
    settings: Settings | None = None,
    retrieval_top_k: int | None = None,
    rerank_top_k: int | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    retrieval_k = retrieval_top_k or settings.retrieval_top_k
    rerank_k = rerank_top_k or settings.rerank_top_k

    t_embed_start = time.perf_counter()
    query_vector = embed_texts([question], settings=settings, task_type="RETRIEVAL_QUERY")[0]
    embed_ms = (time.perf_counter() - t_embed_start) * 1000

    t_ret_start = time.perf_counter()
    qdrant = _get_qdrant_client(settings)
    if not qdrant.collection_exists(collection_name=settings.qdrant_collection):
        return {
            "embed_ms": embed_ms,
            "retrieval_ms": (time.perf_counter() - t_ret_start) * 1000,
            "rerank_ms": 0.0,
            "retrieved": [],
            "reranked": [],
        }

    search_res = qdrant.query_points(
        collection_name=settings.qdrant_collection,
        query=query_vector,
        limit=retrieval_k,
        with_payload=True,
    )
    retrieval_ms = (time.perf_counter() - t_ret_start) * 1000

    hits = search_res.points or []
    if not hits:
        return {
            "embed_ms": embed_ms,
            "retrieval_ms": retrieval_ms,
            "rerank_ms": 0.0,
            "retrieved": [],
            "reranked": [],
        }

    passages = []
    for hit in hits:
        payload = hit.payload or {}
        passages.append(
            {
                "id": str(hit.id),
                "text": payload.get("text", ""),
                "meta": {
                    "source": payload.get("source", "unknown"),
                    "doc_id": payload.get("doc_id", ""),
                    "chunk_index": payload.get("chunk_index", 0),
                    "total_chunks": payload.get("total_chunks", 0),
                    "token_count": payload.get("token_count", 0),
                    "retrieval_score": float(hit.score),
                },
            }
        )

    t_rerank_start = time.perf_counter()
    ranker = _get_ranker(settings.flashrank_model)

    # ms-marco-MiniLM-L-12-v2 truncates inputs beyond ~512 tokens (~350-400 words).
    # Split 800-1200 token chunks into overlapping ~320-word windows for FlashRank scoring
    # and take each chunk's max window score while preserving the full chunk text.
    window_passages: list[dict[str, Any]] = []
    passage_by_id: dict[str, dict[str, Any]] = {}
    for p in passages:
        passage_by_id[p["id"]] = p
        words = p["text"].split()
        if len(words) <= 320:
            window_passages.append({"id": f"{p['id']}::0", "text": p["text"], "meta": {"parent_id": p["id"]}})
        else:
            step_words = 180
            idx_w = 0
            for start_w in range(0, len(words), step_words):
                slice_words = words[start_w : start_w + 320]
                window_passages.append(
                    {
                        "id": f"{p['id']}::{idx_w}",
                        "text": " ".join(slice_words),
                        "meta": {"parent_id": p["id"]},
                    }
                )
                idx_w += 1
                if start_w + 320 >= len(words):
                    break

    rerank_req = RerankRequest(query=question, passages=window_passages)
    window_results = ranker.rerank(rerank_req)

    best_score_by_id: dict[str, float] = {}
    for item in window_results:
        parent_id = item.get("meta", {}).get("parent_id") or str(item.get("id", "")).split("::")[0]
        score = float(item.get("score", 0.0))
        if parent_id not in best_score_by_id or score > best_score_by_id[parent_id]:
            best_score_by_id[parent_id] = score

    reranked_raw = sorted(
        (
            {
                "id": pid,
                "text": passage_by_id[pid]["text"],
                "meta": passage_by_id[pid]["meta"],
                "score": best_score_by_id.get(pid, 0.0),
            }
            for pid in passage_by_id
        ),
        key=lambda x: x["score"],
        reverse=True,
    )[:rerank_k]
    rerank_ms = (time.perf_counter() - t_rerank_start) * 1000

    reranked_formatted = []
    for idx, item in enumerate(reranked_raw, start=1):
        meta = item.get("meta", {})
        reranked_formatted.append(
            {
                "citation_id": idx,
                "chunk_id": str(item.get("id", "")),
                "source": meta.get("source", "unknown"),
                "doc_id": meta.get("doc_id", ""),
                "chunk_index": meta.get("chunk_index", 0),
                "total_chunks": meta.get("total_chunks", 0),
                "token_count": meta.get("token_count", 0),
                "retrieval_score": round(float(meta.get("retrieval_score", 0.0)), 4),
                "rerank_score": round(float(item.get("score", 0.0)), 4),
                "text": item.get("text", ""),
            }
        )

    retrieved_formatted = [
        {
            "chunk_id": p["id"],
            "source": p["meta"]["source"],
            "chunk_index": p["meta"]["chunk_index"],
            "retrieval_score": round(float(p["meta"]["retrieval_score"]), 4),
            "text": p["text"],
        }
        for p in passages
    ]

    return {
        "embed_ms": embed_ms,
        "retrieval_ms": retrieval_ms,
        "rerank_ms": rerank_ms,
        "retrieved": retrieved_formatted,
        "reranked": reranked_formatted,
    }


def _normalize_answer_text(answer_text: str) -> str:
    # Convert OpenAI-style 【1†L1-L3】 or 【1】 citations to ASCII [1]
    normalized = re.sub(r"【(\d+)(?:†[^】]*)?】", r"[\1]", answer_text)
    # Normalize narrow/non-breaking spaces and non-breaking hyphens
    normalized = normalized.replace("\u202f", " ").replace("\u00a0", " ").replace("\u2011", "-")
    # Remove stray whitespace before percentage signs (e.g. "99.95 %" -> "99.95%")
    normalized = re.sub(r"(\d)\s+%", r"\1%", normalized)
    return normalized.strip()


def _extract_citation_numbers(answer_text: str, max_citation: int) -> list[int]:
    matches = re.findall(r"\[(\d+)\]", answer_text)
    seen: list[int] = []
    for m in matches:
        num = int(m)
        if 1 <= num <= max_citation and num not in seen:
            seen.append(num)
    return seen


def answer_question(question: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    t0 = time.perf_counter()

    cleaned_q = question.strip()
    if not cleaned_q:
        raise ValueError("Question cannot be empty.")

    stage = retrieve_and_rerank(cleaned_q, settings=settings)
    reranked = stage["reranked"]

    if not reranked:
        total_ms = (time.perf_counter() - t0) * 1000
        return {
            "answer": "No indexed documents were found in the vector store. Please index a document or paste text first.",
            "citations": [],
            "used_citation_ids": [],
            "timing_ms": {
                "embed_ms": round(stage["embed_ms"], 2),
                "retrieval_ms": round(stage["retrieval_ms"], 2),
                "rerank_ms": round(stage["rerank_ms"], 2),
                "llm_ms": 0.0,
                "total_ms": round(total_ms, 2),
            },
            "usage": {
                "query_embed_tokens": count_tokens(cleaned_q),
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": count_tokens(cleaned_q),
                "estimated_cost_usd": 0.0,
            },
            "models": {
                "embedding": settings.gemini_embed_model,
                "reranker": settings.flashrank_model,
                "llm": settings.groq_model,
            },
        }

    context_blocks = []
    for item in reranked:
        context_blocks.append(
            f"EXCERPT [{item['citation_id']}] (Source: {item['source']}, Chunk {item['chunk_index']}/{item['total_chunks']})\n"
            f"{item['text']}"
        )
    context_str = "\n\n---\n\n".join(context_blocks)

    system_prompt = (
        "You are a precise assistant answering questions strictly from the provided EXCERPT blocks.\n"
        "Rules:\n"
        "1. Answer ONLY using facts explicitly present in the provided EXCERPT blocks.\n"
        "2. Cite supporting excerpts inline immediately after each claim using ONLY ASCII square brackets "
        "matching the EXCERPT number, such as [1] or [1][2]. Never use document section numbers or 【】 brackets.\n"
        "3. Do NOT invent facts, citations, or outside knowledge.\n"
        "4. If the excerpts do not contain the answer, clearly say: "
        "\"I could not find enough information in the indexed documents to answer that.\""
    )
    user_prompt = f"Context Excerpts:\n{context_str}\n\nQuestion: {cleaned_q}\n\nAnswer with ASCII [n] inline citations:"

    t_llm_start = time.perf_counter()
    groq_client = _get_groq_client(settings)
    completion_kwargs: dict[str, Any] = {
        "model": settings.groq_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 1500,
    }
    if "gpt-oss" in settings.groq_model.lower():
        completion_kwargs["reasoning_effort"] = "low"
    completion = groq_client.chat.completions.create(**completion_kwargs)
    llm_ms = (time.perf_counter() - t_llm_start) * 1000

    raw_answer = (completion.choices[0].message.content or "").strip()
    answer_text = _normalize_answer_text(raw_answer)
    used_ids = _extract_citation_numbers(answer_text, len(reranked))

    citations = [
        {
            **item,
            "cited": item["citation_id"] in used_ids,
        }
        for item in reranked
    ]

    usage_obj = getattr(completion, "usage", None)
    prompt_tokens = getattr(usage_obj, "prompt_tokens", None) or count_tokens(system_prompt + user_prompt)
    completion_tokens = getattr(usage_obj, "completion_tokens", None) or count_tokens(answer_text)
    query_embed_tokens = count_tokens(cleaned_q)
    total_tokens = query_embed_tokens + prompt_tokens + completion_tokens

    est_cost = (
        (query_embed_tokens / 1_000_000) * GEMINI_EMBED_USD_PER_1M
        + (prompt_tokens / 1_000_000) * GROQ_INPUT_USD_PER_1M
        + (completion_tokens / 1_000_000) * GROQ_OUTPUT_USD_PER_1M
    )
    total_ms = (time.perf_counter() - t0) * 1000

    return {
        "answer": answer_text,
        "citations": citations,
        "used_citation_ids": used_ids,
        "timing_ms": {
            "embed_ms": round(stage["embed_ms"], 2),
            "retrieval_ms": round(stage["retrieval_ms"], 2),
            "rerank_ms": round(stage["rerank_ms"], 2),
            "llm_ms": round(llm_ms, 2),
            "total_ms": round(total_ms, 2),
        },
        "usage": {
            "query_embed_tokens": query_embed_tokens,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": round(est_cost, 6),
        },
        "models": {
            "embedding": settings.gemini_embed_model,
            "reranker": settings.flashrank_model,
            "llm": settings.groq_model,
        },
    }
