import json
import statistics
import time
from pathlib import Path

from ..core import generation_qcm
from ..prompts import MODES, build_section_context


def run_benchmark(documents, llm_client, repeats=2,
                  out_path="data/us37/benchmark_raw.json"):
    """
    documents : [{"id", "path", "subject", "case"}]
    case : "courte" | "chiffree" | "formules" | "standard"
    """

    generation_qcm(documents[0]["path"], llm_client, prompt_mode="topic_only")

    results = []
    for doc in documents:
        for mode in MODES:
            durations, questions = [], []
            for i in range(repeats):
                t0 = time.perf_counter()
                qs = generation_qcm(doc["path"], llm_client, prompt_mode=mode)
                durations.append(time.perf_counter() - t0)
                if i == 0:
                    questions = qs  

            context_chars = sum(
                len(build_section_context(q.get("section") or {}, mode))
                for q in questions
            )
            results.append({
                "doc_id": doc["id"],
                "subject": doc["subject"],
                "case": doc["case"],
                "mode": mode,
                "latency_s": round(statistics.median(durations), 2),
                "n_questions": len(questions),
                "context_chars": context_chars,
                "questions": questions,
            })
            print(f"[{doc['id']}] {mode}: {results[-1]['latency_s']} s, "
                  f"{len(questions)} questions")

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(
        json.dumps(results, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return results