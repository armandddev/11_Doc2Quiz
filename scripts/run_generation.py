import json
import sys
from pathlib import Path

sys.path.insert(0, "src")

from Doc2Quiz.service.comparison.benchmark import run_benchmark
from Doc2Quiz.service.comparison.blind_export import export_blind_sheets
from Doc2Quiz.service.comparison import analysis


def build_llm_client():
    from Doc2Quiz.ollama_client.ollama_wrapper import OllamaWrapper
    return OllamaWrapper()   


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "generate"
    if cmd == "generate":
        docs = json.loads(Path("data/documents.json").read_text(encoding="utf-8"))
        results = run_benchmark(docs, build_llm_client())
        export_blind_sheets(results)
        print("OK. Fais noter a_noter_aveugle.csv puis a_noter_ancrage.csv.")
    elif cmd == "analyze":
        print(analysis.score_tables()); print(analysis.timing_table())