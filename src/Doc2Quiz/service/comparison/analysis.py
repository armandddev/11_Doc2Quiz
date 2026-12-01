import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

CRITERES = ["pertinence_1_3", "precision_1_3", "difficulte_1_3"]


def _mean(values):
    vals = [v for v in values if v is not None]
    return round(statistics.mean(vals), 2) if vals else None


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def score_tables(data_dir="data/us37"):
    key = json.loads(Path(f"{data_dir}/cle_secrete.json").read_text(encoding="utf-8"))
    rows = list(csv.DictReader(open(f"{data_dir}/a_noter_aveugle.csv", encoding="utf-8")))
    ancrage = {r["question_id"]: _num(r["ancrage_1_3"])
               for r in csv.DictReader(open(f"{data_dir}/a_noter_ancrage.csv", encoding="utf-8"))}

    groups = defaultdict(lambda: defaultdict(list))  # (case, mode) -> critère -> notes
    for r in rows:
        meta = key[r["question_id"]]
        g = groups[(meta["case"], meta["mode"])]
        for c in CRITERES:
            g[c].append(_num(r[c]))
        g["ancrage_1_3"].append(ancrage.get(r["question_id"]))

    lines = ["| Cas | Mode | Pertinence | Précision | Difficulté | Ancrage | N |",
             "|---|---|---|---|---|---|---|"]
    for (case, mode), g in sorted(groups.items()):
        lines.append(f"| {case} | {mode} | " +
                     " | ".join(str(_mean(g[c])) for c in CRITERES + ["ancrage_1_3"]) +
                     f" | {len(g['pertinence_1_3'])} |")
    return "\n".join(lines)


def timing_table(data_dir="data/us37"):
    raw = json.loads(Path(f"{data_dir}/benchmark_raw.json").read_text(encoding="utf-8"))
    by_doc = defaultdict(dict)
    for r in raw:
        by_doc[(r["doc_id"], r["case"])][r["mode"]] = r

    lines = ["| Document | Cas | Full (s) | Topic (s) | Gain temps | Contexte (car.) full → topic |",
             "|---|---|---|---|---|---|"]
    for (doc, case), m in by_doc.items():
        f, t = m["full"], m["topic_only"]
        gain = round((f["latency_s"] - t["latency_s"]) / f["latency_s"] * 100, 1)
        lines.append(f"| {doc} | {case} | {f['latency_s']} | {t['latency_s']} | {gain} % | "
                     f"{f['context_chars']} → {t['context_chars']} |")
    return "\n".join(lines)


if __name__ == "__main__":
    out = "## Scores moyens (1-3)\n\n" + score_tables() + "\n\n## Gain de temps\n\n" + timing_table()
    Path("docs/us37_resultats.md").write_text(out, encoding="utf-8")
    print(out)