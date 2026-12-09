# Mini RAG Prototype

A minimal end-to-end Retrieval-Augmented Generation (RAG) prototype built with **React + Vite + Tailwind CSS**, **FastAPI**, **Qdrant Cloud**, **Gemini Embeddings**, **FlashRank**, and **Groq LLM**.

---

## Architecture

```text
Document Upload (.pdf/.txt/.md/.csv/.json) or Pasted Text
  │
  ▼
Text Extraction & Normalization (pypdf / UTF-8)
  │
  ▼
Token Chunking (tiktoken cl100k_base: 1000 tokens, 120-token / 12% overlap)
  │
  ▼
Gemini Embeddings (gemini-embedding-001, RETRIEVAL_DOCUMENT / RETRIEVAL_QUERY)
  │
  ▼
Qdrant Cloud (Cosine similarity vector search, top-12 candidates)
  │
  ▼
FlashRank Reranker (ms-marco-MiniLM-L-12-v2, top-5 passages)
  │
  ▼
Groq LLM (openai/gpt-oss-120b, strict grounded prompt)
  │
  ▼
Answer with Inline Citations [1], [2], ... + Source Metadata + Timing & Cost Estimates
```

### Project Structure

```text
.
├── backend/
│   ├── config.py          # Environment-backed configuration
│   ├── main.py            # FastAPI endpoints (/health, /index, /query)
│   ├── rag.py             # Extraction, chunking, embeddings, Qdrant, FlashRank, Groq
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.jsx        # Upload/paste UI, Q&A, clickable citations, metrics
│   │   ├── index.css
│   │   └── main.jsx
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   └── .env.example
├── eval/
│   ├── sample_corpus.md   # Multi-section test handbook (~1,000+ tokens)
│   ├── eval_dataset.json  # 8 gold Q/A pairs with expected facts & keywords
│   └── run_eval.py        # Computes Precision@K, Recall@K, and Answer+Citation success
└── README.md
```

---

## Setup Instructions

### 1. Prerequisites
- Python 3.11+ (tested on Python 3.14)
- Node.js 20+ and npm
- API keys / credentials:
  - [Google AI Studio (Gemini API Key)](https://aistudio.google.com/)
  - [Groq Console (Groq API Key)](https://console.groq.com/)
  - [Qdrant Cloud (Cluster URL & API Key)](https://cloud.qdrant.io/)

### 2. Backend Setup

```bash
cd backend
python -m venv venv

# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS / Linux:
# source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` with your credentials:

```env
GEMINI_API_KEY=...
GROQ_API_KEY=...
QDRANT_URL=https://your-cluster.qdrant.io:6333
QDRANT_API_KEY=...
QDRANT_COLLECTION=mini_rag_docs
CORS_ORIGINS=http://localhost:5173
```

Run the backend:

```bash
uvicorn main:app --reload --port 8000
```

### 3. Frontend Setup

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open `http://localhost:5173`.

---

## Evaluation

Run the evaluation suite (requires valid keys in `backend/.env`):

```bash
python eval/run_eval.py
```

The script indexes `eval/sample_corpus.md` into an isolated `mini_rag_eval` Qdrant collection and evaluates 8 gold Q/A pairs on:
- **Precision@K** (`K = 3` post-FlashRank reranking)
- **Recall@K** (fraction of required ground-truth facts retrieved in top-K)
- **Answer + Citation Success Rate** (all expected facts present in Groq answer AND valid inline `[n]` citations included)

> **Actual Observed Evaluation Results (`eval/latest_results.json`):**
> - **Corpus:** `eval/sample_corpus.md` (`4` chunks of `[1000, 1000, 1000, 721]` tokens, indexed in `5,102.74 ms`, est. `$0.000558`)
> - **Dataset:** `8` gold Q/A pairs (`eval/eval_dataset.json`)
> - **Avg Precision@3:** `37.50%` *(theoretical ceiling is `37.50%` because 7/8 questions map to 1 relevant chunk out of 4 (`1/3 = 33.33%`) and 1/8 spans 2 overlapping chunks (`2/3 = 66.67%`))*
> - **Avg Recall@3:** `100.00%` (`8/8` questions retrieved all ground-truth facts in top-3 FlashRank passages)
> - **Answer + Citation Success Rate:** `100.00%` (`8/8` answers matched all expected facts and included valid `[n]` inline citations)
> - **Observed End-to-End Query Latency:** `5.54 s – 6.59 s` unthrottled (`q1`–`q2`), `27.55 s – 29.74 s` when Groq SDK waits on free-tier per-minute token rate-limit (`429`) retries during back-to-back batch runs.

---

## Deployment Guide

### Backend (Render / Railway)
- **Root Directory:** `backend`
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Environment Variables:** `GEMINI_API_KEY`, `GROQ_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION`, `CORS_ORIGINS` (set to your deployed frontend URL).

### Frontend (Vercel / Netlify)
- **Root Directory:** `frontend`
- **Build Command:** `npm run build`
- **Output Directory:** `dist`
- **Environment Variable:** `VITE_API_URL` (set to your deployed backend URL).

---

## Remarks: Limitations & Trade-offs

1. **Fixed-Token Chunking vs. Semantic Splitting:** Uses `tiktoken` (`cl100k_base`) fixed windows of `1000` tokens with `120`-token (`12%`) overlap. This reliably satisfies the 800–1200 token requirement and preserves cross-boundary context, though it may split mid-paragraph or mid-table without layout-aware Markdown/PDF section parsing.
2. **Single Shared Collection:** All documents are stored in a single Qdrant collection (`QDRANT_COLLECTION`) with an optional "Replace existing collection" toggle. Multi-tenant isolation or per-session document filtering is omitted intentionally to avoid authentication/session complexity.
3. **PDF Extraction Scope:** Uses `pypdf` for digital PDFs. Scanned/image-only PDFs without embedded text will yield empty text because OCR is out of scope.
4. **FlashRank Cold Start & Memory:** `ms-marco-MiniLM-L-12-v2` downloads and caches its ONNX weights locally on first query (~30–50 MB), adding one-time startup latency on serverless or ephemeral containers.
5. **Approximate Cost Estimates:** Token counts come from Groq `usage` metadata and `tiktoken`, while USD cost figures are static rate estimates (`$0.15/1M` embed, `$0.59/1M` prompt, `$0.79/1M` completion) for observability only—free-tier usage may cost `$0`.
