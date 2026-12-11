from __future__ import annotations

import argparse
import csv
import random
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

SEP = ";"  
MODES = ("full", "topic_only")
CRITERIA = ("pertinence", "precision", "difficulte")


# Utilitaires
def section_text(section: dict) -> str:
    return str(section.get("text") or section.get("content") or "")


def extract_sections(path: Path) -> list[dict]:
    """Extrait les sections d'un .pdf, .md ou .txt (un .txt est lu comme du Markdown)."""
    if not path.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {path.resolve()}")
    from shared.document import extractFromMd, extractFromPdf

    ext = path.suffix.lower()
    if ext == ".pdf":
        document = extractFromPdf(str(path))
    elif ext in (".md", ".txt"):
        document = extractFromMd(str(path))
    else:
        raise ValueError(f"Format non supporté : {ext}")
    return document.get("sections", [])


def usable_sections(sections: list[dict]) -> list[tuple[int, dict]]:
    """Sections avec titre ET contenu (topic_only a besoin du titre). Index 1-based."""
    return [
        (i, s)
        for i, s in enumerate(sections, start=1)
        if isinstance(s, dict) and str(s.get("title", "")).strip() and section_text(s).strip()
    ]


def pick_sections(usable: list[tuple[int, dict]], per_doc: int) -> list[tuple[int, dict]]:
    """Choisit per_doc sections réparties régulièrement dans le document."""
    if len(usable) <= per_doc:
        return usable
    step = len(usable) / per_doc
    return [usable[int(k * step + step / 2)] for k in range(per_doc)]


def parse_select(values: list[str]) -> dict[str, list[int]]:
    selected: dict[str, list[int]] = {}
    for value in values or []:
        name, _, indices = value.partition("=")
        selected[name.strip()] = [int(x) for x in indices.split(",") if x.strip()]
    return selected


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    # utf-8-sig : Excel ouvre correctement les accents
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=SEP)
        writer.writerow(header)
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=SEP))


def to_float(value) -> float | None:
    try:
        return float(str(value).strip().replace(",", "."))
    except ValueError:
        return None



# generate
def cmd_generate(args: argparse.Namespace) -> None:
    from Doc2Quiz.ollama_client import OllamaWrapper
    from Doc2Quiz.service.core import generate_qcm_question

    selected = parse_select(args.select)
    jobs: list[dict] = []  # une entrée par section retenue

    for raw_path in args.files:
        path = Path(raw_path)
        print(f"[extraction] {path.name} …", flush=True)
        sections = extract_sections(path)  # extrait UNE fois : même texte pour les 2 modes
        usable = usable_sections(sections)

        if args.list:
            print(f"\n{path.name} — {len(usable)} section(s) exploitable(s) :")
            for idx, sec in usable:
                print(f"  {idx:>3}  {len(section_text(sec)):>6} car.  {sec['title'][:70]}")
            continue

        if path.name in selected:
            wanted = set(selected[path.name])
            chosen = [(i, s) for i, s in usable if i in wanted]
        else:
            chosen = pick_sections(usable, args.per_doc)

        for idx, sec in chosen:
            jobs.append({"doc": path.name, "matiere": path.stem, "index": idx, "section": sec})

    if args.list:
        return
    if len(jobs) < 5:
        print(f"⚠️  Seulement {len(jobs)} section(s) retenue(s) : l'US en demande au moins 5.")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    llm = OllamaWrapper()

    print("[warm-up] chargement du modèle (non mesuré) …", flush=True)
    llm.generate_text("Réponds OK.", options={"num_predict": 5})

    records: list[dict] = []
    for job_n, job in enumerate(jobs):
        sec = job["section"]
        title = str(sec["title"]).strip()
        text = section_text(sec)
        order = MODES if job_n % 2 == 0 else tuple(reversed(MODES))

        for mode in order:
            excluded: list[str] = []
            for n in range(1, args.questions_per_section + 1):
                metrics: dict = {}
                t0 = time.perf_counter()
                q = generate_qcm_question(
                    text,
                    args.level,
                    args.revision,
                    llm,
                    excluded_questions=excluded or None,
                    section_title=title,
                    prompt_mode=mode,
                    metrics=metrics,
                )
                elapsed = time.perf_counter() - t0
                ok = bool(q.get("question"))
                if ok:
                    excluded.append(q["question"])
                print(
                    f"[{job['doc']} §{job['index']}] {mode:<10} q{n} "
                    f"{elapsed:6.1f}s  prompt={metrics.get('prompt_tokens')} "
                    f"tentatives={metrics.get('attempts')} {'OK' if ok else 'ÉCHEC'}",
                    flush=True,
                )
                records.append({
                    "job": job, "mode": mode, "n": n, "q": q, "ok": ok,
                    "elapsed": elapsed, "metrics": metrics, "chars": len(text),
                })

    # mesures (non anonymisées)
    write_csv(
        out / "mesures_temps.csv",
        ["document", "section_index", "section_titre", "section_chars", "mode",
         "question_n", "elapsed_s", "prompt_tokens", "output_tokens", "attempts", "ok"],
        [[r["job"]["doc"], r["job"]["index"], r["job"]["section"]["title"], r["chars"],
          r["mode"], r["n"], round(r["elapsed"], 2),
          r["metrics"].get("prompt_tokens"), r["metrics"].get("output_tokens"),
          r["metrics"].get("attempts"), int(r["ok"])]
         for r in records],
    )

    # fichiers pour le double aveugle 
    valid = [r for r in records if r["ok"]]
    random.Random(args.seed).shuffle(valid)
    blind_rows, key_rows = [], []
    for i, r in enumerate(valid, start=1):
        qid = f"Q{i:03d}"
        q = r["q"]
        blind_rows.append([
            qid, r["job"]["matiere"], r["job"]["section"]["title"],
            q["question"], " | ".join(q.get("options", [])), q.get("correct", ""),
            "", "", "",
        ])
        key_rows.append([qid, r["mode"], r["job"]["doc"], r["job"]["index"]])

    write_csv(out / "evaluation_aveugle.csv",
              ["id", "matiere", "section", "question", "options", "bonne_reponse",
               "pertinence", "precision", "difficulte"],
              blind_rows)
    write_csv(out / "cle_mapping.csv", ["id", "mode", "document", "section_index"], key_rows)

    print(f"\n✅ {len(valid)} question(s) valides sur {len(records)} → {out}/")
    print("   - evaluation_aveugle.csv : À DONNER à l'évaluateur (notes de 1 à 5)")
    print("   - cle_mapping.csv        : À GARDER (ne pas montrer à l'évaluateur)")
    print("   - mesures_temps.csv      : temps, tokens, tentatives")



# analyze
def mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def fmt(value, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def gain(full: float | None, topic: float | None) -> str:
    if not full or topic is None:
        return "—"
    return f"{(full - topic) / full * 100:+.0f} %"


def cmd_analyze(args: argparse.Namespace) -> None:
    folder = Path(args.folder)
    blind = read_csv(folder / "evaluation_aveugle.csv")
    key = {r["id"]: r for r in read_csv(folder / "cle_mapping.csv")}
    measures = read_csv(folder / "mesures_temps.csv")

    # scores par mode / par section 
    by_mode: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_section: dict[tuple[str, str], dict[str, dict[str, list[float]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list)))
    unscored = 0
    for row in blind:
        k = key.get(row["id"])
        if not k:
            continue
        scores = {c: to_float(row.get(c)) for c in CRITERIA}
        if any(v is None for v in scores.values()):
            unscored += 1
            continue
        section_key = (k["document"], k["section_index"])
        for c, v in scores.items():
            by_mode[k["mode"]][c].append(v)
            by_section[section_key][k["mode"]][c].append(v)

    lines: list[str] = []
    lines.append("## Scores moyens par mode (1 à 5)\n")
    lines.append("| Critère | full | topic_only | Écart (topic − full) |")
    lines.append("|---|---|---|---|")
    for c in CRITERIA:
        f_, t_ = mean(by_mode["full"][c]), mean(by_mode["topic_only"][c])
        diff = None if f_ is None or t_ is None else t_ - f_
        lines.append(f"| {c} | {fmt(f_)} | {fmt(t_)} | {fmt(diff)} |")
    n_full = len(by_mode["full"]["pertinence"])
    n_topic = len(by_mode["topic_only"]["pertinence"])
    lines.append(f"\nQuestions notées : full = {n_full}, topic_only = {n_topic}"
                 + (f" ({unscored} non notée(s) ignorée(s))" if unscored else "") + ".")
    lines.append("La difficulté n'est pas un score de qualité : on compare le niveau perçu à "
                 "celui visé (voir le niveau choisi à la génération).\n")

    lines.append("## Scores par section\n")
    lines.append("| Document | § | Mode | Pertinence | Précision | Difficulté |")
    lines.append("|---|---|---|---|---|---|")
    for (doc, idx), modes in sorted(by_section.items(), key=lambda x: (x[0][0], int(x[0][1]))):
        for mode in MODES:
            d = modes.get(mode, {})
            lines.append(f"| {doc} | {idx} | {mode} | {fmt(mean(d.get('pertinence', [])))} | "
                         f"{fmt(mean(d.get('precision', [])))} | {fmt(mean(d.get('difficulte', [])))} |")

    # gain de temps 
    first = [m for m in measures if m["question_n"] == "1"]
    time_by: dict[tuple[str, str], dict[str, dict[str, float | None]]] = {}
    for m in first:
        sec_key = (m["document"], m["section_index"])
        time_by.setdefault(sec_key, {})[m["mode"]] = {
            "elapsed": to_float(m["elapsed_s"]),
            "prompt": to_float(m["prompt_tokens"]),
            "attempts": to_float(m["attempts"]),
            "chars": to_float(m["section_chars"]),
        }

    lines.append("\n## Gain de temps (1re question de chaque section)\n")
    lines.append("| Document | § | Caractères | Durée full (s) | Durée topic (s) | Gain durée | "
                 "Tokens prompt full | Tokens prompt topic | Gain tokens | Tentatives full/topic |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    totals = {mode: {"elapsed": [], "prompt": []} for mode in MODES}
    for (doc, idx), modes in sorted(time_by.items(), key=lambda x: (x[0][0], int(x[0][1]))):
        f_, t_ = modes.get("full", {}), modes.get("topic_only", {})
        for mode, d in (("full", f_), ("topic_only", t_)):
            if d.get("elapsed") is not None:
                totals[mode]["elapsed"].append(d["elapsed"])
            if d.get("prompt") is not None:
                totals[mode]["prompt"].append(d["prompt"])
        lines.append(
            f"| {doc} | {idx} | {fmt(f_.get('chars'), 0)} | {fmt(f_.get('elapsed'), 1)} | "
            f"{fmt(t_.get('elapsed'), 1)} | {gain(f_.get('elapsed'), t_.get('elapsed'))} | "
            f"{fmt(f_.get('prompt'), 0)} | {fmt(t_.get('prompt'), 0)} | "
            f"{gain(f_.get('prompt'), t_.get('prompt'))} | "
            f"{fmt(f_.get('attempts'), 0)}/{fmt(t_.get('attempts'), 0)} |")
    me_f, me_t = mean(totals["full"]["elapsed"]), mean(totals["topic_only"]["elapsed"])
    mp_f, mp_t = mean(totals["full"]["prompt"]), mean(totals["topic_only"]["prompt"])
    lines.append(f"| **Moyenne** | | | {fmt(me_f, 1)} | {fmt(me_t, 1)} | {gain(me_f, me_t)} | "
                 f"{fmt(mp_f, 0)} | {fmt(mp_t, 0)} | {gain(mp_f, mp_t)} | |")
    lines.append("\nLes tentatives (retries anti-verbatim / JSON invalide) allongent la durée : "
                 "à commenter dans le rapport quand elles diffèrent entre les deux modes.")

    report = "\n".join(lines)
    (folder / "tableaux_rapport.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"\n✅ Tableaux écrits dans {folder / 'tableaux_rapport.md'}")



# CLI
def main() -> None:
    parser = argparse.ArgumentParser(description="US-37 : comparaison full vs topic_only")
    sub = parser.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="Génère les questions dans les deux modes")
    g.add_argument("files", nargs="+", help="Documents .pdf / .md / .txt (idéalement 1 par matière)")
    g.add_argument("--per-doc", type=int, default=2, help="Sections tirées par document (défaut 2)")
    g.add_argument("--select", action="append",
                   help='Choisir les sections : "fichier.md=2,5" (répétable). Voir --list.')
    g.add_argument("--list", action="store_true", help="Lister les sections de chaque document et quitter")
    g.add_argument("--questions-per-section", type=int, default=2)
    g.add_argument("--level", default="Licence")
    g.add_argument("--revision", default="Les deux")
    g.add_argument("--seed", type=int, default=37, help="Graine du mélange des questions")
    g.add_argument("--out", default="comparison_us37")
    g.set_defaults(func=cmd_generate)

    a = sub.add_parser("analyze", help="Calcule les tableaux du rapport")
    a.add_argument("folder", help="Dossier produit par generate")
    a.set_defaults(func=cmd_analyze)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())