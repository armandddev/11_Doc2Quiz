import argparse, json, re, time
from pathlib import Path

from Doc2Quiz.service.vlm_service import VLMService
from Doc2Quiz.service.vlm_prompts import PROMPTS


GROUND_TRUTH = {
    "venn": {
        "description": "Diagramme de Venn à 3 ensembles A, B, C dans un rectangle. AUCUNE zone coloriée ni hachurée (vierge, à compléter).",
        "requis": [
            ("cite A, B et C", r"(?s)(?=.*\bA\b)(?=.*\bB\b)(?=.*\bC\b)"),
            ("3 ensembles/cercles/ellipses", r"(trois|3)\s+(ensembles|cercles|ellipses)|three"),
            ("rectangle / univers", r"rectangle|univers|ensemble\s+E"),
            ("dit vierge / non colorié", r"vierge|vide|non\s+(colori|hachur|ombr)|aucune\s+zone|sans\s+(colori|hachur|ombr)|pas\s+(de\s+)?(zone|colori|hachur|ombr)"),
        ],
        "alertes": [
            ("zone coloriée inventée ? (à vérifier)", r"(zone|région|partie)s?\s+(est|sont)?\s*(coloré|colorié|hachuré|ombré|grisé)e?s?\b"),
            ("résolution de l'exercice ? (à vérifier)", r"(correspond à|représente) (l'ensemble|la région).{0,40}\(A"),
        ],
    },
    "ex3": {
        "description": (
            "Énoncé : « Soit A, B, C des sous-ensembles d'un ensemble E. Montrer les égalités suivantes : "
            "1. A ∪ non(A∩B) = E ; 2. non((A∩B) ∪ non(A) ∪ non(B)) = ∅ ; "
            "3. A ∩ (B∪C) = (A∩B∩C) ∪ (A∩non(B)∩C) ∪ (A∩B∩non(C)) »"
        ),
        "requis": [
            ("3 égalités", r"(?s)(=.*){3,}"),
            ("égalité 1 : = E", r"=\s*E\b"),
            ("égalité 2 : = ∅/φ", r"=\s*(∅|φ|Φ|\\emptyset|\\varnothing|\\phi|ensemble vide)"),
            ("égalité 3 : A ∩ (B ∪ C)", r"A\s*(∩|\\cap)\s*\(\s*B\s*(∪|\\cup)\s*C\s*\)"),
            ("3e égalité : A∩B∩C", r"A\s*(∩|\\cap)\s*B\s*(∩|\\cap)\s*C"),
            ("complémentaire noté", r"non\s*\(|\\overline|\\bar|complément|barre|\u0305|\u0304"),
            ("consigne « montrer »", r"[Mm]ontrer|démontrer|prouver"),
        ],
        "alertes": [
            ("démonstration faite à la place ? (à vérifier)", r"(donc|on a bien|CQFD|ce qui prouve|démonstration\s*:)"),
            ("LaTeX malgré la consigne texte simple", r"\\(overline|bar|cap|cup)\b|\$"),
        ],
    },
}


def auto_score(stem: str, text: str):
    gt = GROUND_TRUTH.get(stem)
    if not gt:
        return "n/a", [], []
    if is_vlm_failure(text):
        return "ECHEC VLM", [], [text]
    ok = [l for l, rx in gt["requis"] if re.search(rx, text)]
    ko = [l for l, _ in gt["requis"] if l not in ok]
    warn = [l for l, rx in gt["alertes"] if re.search(rx, text)]
    return f"{len(ok)}/{len(gt['requis'])}", ko, warn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--prompts", default=",".join(PROMPTS))
    ap.add_argument("--ctx", default="actuel,corrige,aucun")
    ap.add_argument("--preprocess", default="legacy", choices=["legacy", "improved"])
    ap.add_argument("--runs", type=int, default=1)
    a = ap.parse_args()

    imgs = sorted(p for p in Path(a.folder).iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
    results = []
    for img in imgs:
        raw = img.read_bytes()
        for ctx_mode in a.ctx.split(","):
            side = img.with_name(f"{img.stem}.ctx_{ctx_mode}.txt")
            ctx = side.read_text() if side.exists() else ""
            for pname in a.prompts.split(","):
                svc = VLMService(prompt_name=pname, preprocess=a.preprocess)
                for k in range(a.runs):
                    t0 = time.time()
                    text = svc.describe_image(raw, context=ctx)
                    results.append({"image": img.stem, "ctx": ctx_mode, "prompt": pname, "run": k,
                                    "secondes": round(time.time() - t0, 1), "texte": text})
                    print(f"{img.stem} | ctx={ctx_mode} | {pname} | run {k} | {results[-1]['secondes']}s", flush=True)
    Path("vlm_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))

    L = ["# Rapport VLM", f"\nModèle : `{VLMService().model}` | prétraitement : {a.preprocess} | runs : {a.runs}\n"]
    for stem in sorted({r["image"] for r in results}):
        L.append(f"\n## {stem}\n")
        if stem in GROUND_TRUTH:
            L.append(f"**Vérité terrain** : {GROUND_TRUTH[stem]['description']}\n")
        L.append("| Prompt | Contexte | Score auto | Manquants | Alertes | Durée moy. |\n|---|---|---|---|---|---|")
        for r in [x for x in results if x["image"] == stem and x["run"] == 0]:
            group = [x for x in results if (x["image"], x["ctx"], x["prompt"]) == (stem, r["ctx"], r["prompt"])]
            sc = [auto_score(stem, g["texte"]) for g in group]
            L.append(f"| {r['prompt']} | {r['ctx']} | {', '.join(s[0] for s in sc)} | "
                     f"{'; '.join(sorted({x for s in sc for x in s[1]})) or '-'} | "
                     f"{'; '.join(sorted({x for s in sc for x in s[2]})) or '-'} | "
                     f"{sum(g['secondes'] for g in group) / len(group):.0f}s |")
        for r in [x for x in results if x["image"] == stem and x["run"] == 0]:
            L.append(f"\n### {r['prompt']} / ctx={r['ctx']}\n```\n{r['texte']}\n```\n"
                     "Grille (0-2) : fidélité __ | formules __ | complétude __ | utilité QCM __ | concision __")
    Path("vlm_report.md").write_text("\n".join(L))
    print("OK -> vlm_results.json, vlm_report.md")


if __name__ == "__main__":
    main()