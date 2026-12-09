import os
from functools import lru_cache
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


class Settings:
    def __init__(self) -> None:
        self.gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
        self.groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip()
        self.qdrant_url: str = os.getenv("QDRANT_URL", "").strip()
        self.qdrant_api_key: str = os.getenv("QDRANT_API_KEY", "").strip()
        self.qdrant_collection: str = os.getenv("QDRANT_COLLECTION", "mini_rag_docs").strip()

        self.gemini_embed_model: str = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001").strip()
        self.groq_model: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
        self.flashrank_model: str = os.getenv("FLASHRANK_MODEL", "ms-marco-MiniLM-L-12-v2").strip()

        self.chunk_size_tokens: int = int(os.getenv("CHUNK_SIZE_TOKENS", "1000"))
        self.chunk_overlap_tokens: int = int(os.getenv("CHUNK_OVERLAP_TOKENS", "120"))
        self.retrieval_top_k: int = int(os.getenv("RETRIEVAL_TOP_K", "12"))
        self.rerank_top_k: int = int(os.getenv("RERANK_TOP_K", "5"))

        raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
        self.cors_origins: list[str] = [o.strip() for o in raw_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
