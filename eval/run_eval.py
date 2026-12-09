from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from config import Settings  # noqa: E402
from rag import answer_question, index_document  # noqa: E402


def _is_chunk_relevant(chunk_text: str, relevant_keywords: list[str]) -> bool:
    lower = chunk_text.lower()
    return any(kw.lower() in lower for kw in relevant_keywords)


def main() -> None:
    eval_dir = Path(__file__).resolve().parent
    corpus_path = eval_dir / "sample_corpus.md"
    dataset_path = eval_dir / "eval_dataset.json"
    output_path = eval_dir / "latest_results.json"

    settings = Settings()
    # Isolate evaluation in its own collection so user documents are untouched
    settings.qdrant_collection = "mini_rag_eval"

    corpus_text = corpus_path.read_text(encoding="utf-8")
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))

    print(f"Indexing evaluation corpus: {corpus_path.name} into collection '{settings.qdrant_collection}'...")
    index_res = index_document(
        text=corpus_text,
        source=corpus_path.name,
        clear_existing=True,
        settings=settings,
    )
    print(
        f"Indexed {index_res['chunks_created']} chunks "
        f"({index_res['total_tokens']} tokens) in {index_res['timing_ms']['total_ms']} ms\n"
    )

    k_eval = min(settings.rerank_top_k, 3)
    results = []

    precision_scores = []
    recall_scores = []
    answer_successes = []

    for idx, item in enumerate(dataset):
        if idx > 0:
            time.sleep(2.0)  # Gentle pacing for Groq free-tier TPM limits

        qid = item["id"]
        question = item["question"]
        expected_facts = item["expected_facts"]
        relevant_keywords = item["relevant_keywords"]

        qa = answer_question(question, settings=settings)
        top_reranked = qa["citations"][:k_eval]

        relevant_hits = sum(
            1 for c in top_reranked if _is_chunk_relevant(c["text"], relevant_keywords)
        )
        precision_at_k = relevant_hits / len(top_reranked) if top_reranked else 0.0

        combined_context = "\n".join(c["text"].lower() for c in top_reranked)
        matched_keywords = sum(
            1 for kw in relevant_keywords if kw.lower() in combined_context
        )
        recall_at_k = matched_keywords / len(relevant_keywords) if relevant_keywords else 0.0

        answer_lower = qa["answer"].lower()
        facts_found = sum(
            1
            for f in expected_facts
            if any(alt.lower() in answer_lower for alt in f.split("|"))
        )
        has_citations = len(qa["used_citation_ids"]) > 0
        passed = (facts_found == len(expected_facts)) and has_citations

        precision_scores.append(precision_at_k)
        recall_scores.append(recall_at_k)
        answer_successes.append(1.0 if passed else 0.0)

        results.append(
            {
                "id": qid,
                "question": question,
                "precision_at_k": round(precision_at_k, 4),
                "recall_at_k": round(recall_at_k, 4),
                "facts_matched": f"{facts_found}/{len(expected_facts)}",
                "used_citation_ids": qa["used_citation_ids"],
                "passed": passed,
                "total_ms": qa["timing_ms"]["total_ms"],
                "answer": qa["answer"],
            }
        )

        status_str = "PASS" if passed else "FAIL"
        print(
            f"[{status_str}] {qid}: P@{k_eval}={precision_at_k:.2f}, "
            f"R@{k_eval}={recall_at_k:.2f}, facts={facts_found}/{len(expected_facts)}, "
            f"citations={qa['used_citation_ids']}, latency={qa['timing_ms']['total_ms']} ms"
        )

    avg_precision = sum(precision_scores) / len(precision_scores)
    avg_recall = sum(recall_scores) / len(recall_scores)
    success_rate = sum(answer_successes) / len(answer_successes)

    summary = {
        "collection": settings.qdrant_collection,
        "k": k_eval,
        "num_questions": len(dataset),
        "avg_precision_at_k": round(avg_precision, 4),
        "avg_recall_at_k": round(avg_recall, 4),
        "answer_citation_success_rate": round(success_rate, 4),
        "index_stats": index_res,
        "results": results,
    }
    output_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n--- Evaluation Summary ---")
    print(f"Questions evaluated : {len(dataset)}")
    print(f"Avg Precision@{k_eval}     : {avg_precision:.2%}")
    print(f"Avg Recall@{k_eval}        : {avg_recall:.2%}")
    print(f"Answer+Cite Success : {success_rate:.2%}")
    print(f"Saved detailed JSON : {output_path}")


if __name__ == "__main__":
    main()
