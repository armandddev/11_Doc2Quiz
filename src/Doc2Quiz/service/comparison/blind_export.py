import csv
import json
import random
import uuid
from pathlib import Path


def _write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


def export_blind_sheets(results, out_dir="data/us37"):
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    blind, grounding, key = [], [], {}

    for r in results:
        for q in r["questions"]:
            qid = uuid.uuid4().hex[:8]
            key[qid] = {"doc_id": r["doc_id"], "mode": r["mode"], "case": r["case"]}
            sec = q.get("section") or {}
            base = {
                "question_id": qid,
                "matiere": r["subject"],
                "question": q["question"],
                "options": "\n".join(q["options"]),
                "bonne_reponse": q["correct"],
            }
            blind.append({**base, "pertinence_1_3": "", "precision_1_3": "",
                          "difficulte_1_3": ""})
            grounding.append({**base,
                              "section": sec.get("title", ""),
                              "ancrage_1_3": ""})

    random.shuffle(blind)
    random.shuffle(grounding)
    _write_csv(f"{out_dir}/a_noter_aveugle.csv", blind)
    _write_csv(f"{out_dir}/a_noter_ancrage.csv", grounding)
    Path(f"{out_dir}/cle_secrete.json").write_text(json.dumps(key), encoding="utf-8")