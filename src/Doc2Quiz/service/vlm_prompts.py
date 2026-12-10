_NOTATION = (
    "Notation des formules, en texte simple, sans LaTeX : union ∪, intersection ∩, "
    "ensemble vide ∅, complémentaire de X écrit non(X). Un trait au-dessus d'une expression "
    "s'applique à TOUTE l'expression sous le trait : écris non( ... ) avec les parenthèses correspondantes."
)

_REGLES = (
    "Règles : réponds en français, 120 mots maximum. Si un élément est illisible, écris [illisible]. "
    "N'invente aucune valeur, légende ou zone coloriée. Ne résous pas l'exercice et ne complète pas les cases vides."
)

PROMPTS = {
    "actuel": (
        "Tu es un assistant pédagogique. Décris et résume ce schéma, graphique ou illustration "
        "de manière claire, factuelle et concise pour qu'un étudiant puisse comprendre son contenu "
        "et ses concepts clés sans voir l'image."
    ),
    "structure": (
        "Tu analyses une image extraite d'un support de cours. Réponds avec exactement ces sections :\n"
        "TYPE : formule, graphique, tableau, diagramme, schéma, photo ou autre\n"
        "CONTENU : ce qui est visible, factuellement (légendes, axes, valeurs, éléments)\n"
        "FORMULES : chaque formule recopiée\n"
        "IDEE CLE : la notion illustrée, en une phrase\n"
        f"{_REGLES}"
    ),
    "garde_fous": (
        "Tu analyses une image extraite d'un support de cours. Réponds avec exactement ces sections :\n"
        "TYPE : formule, graphique, tableau, diagramme, schéma, photo ou autre\n"
        "ETAT : vierge (à compléter), complété, ou énoncé seul. Précise si des zones sont coloriées ou non, "
        "si des cases sont vides ou remplies.\n"
        "CONTENU : uniquement ce qui est visible.\n"
        "FORMULES : chaque formule recopiée symbole par symbole.\n"
        "IDEE CLE : la notion illustrée, en une phrase.\n"
        f"{_REGLES}"
    ),
    "maths": (
        "Tu analyses une image extraite d'un cours ou d'un TD de mathématiques. "
        "Réponds avec exactement ces sections :\n"
        "TYPE : formule, énoncé, diagramme de Venn, tableau (vérité/appartenance), graphique, schéma, autre\n"
        "ETAT : vierge (à compléter), complété, ou énoncé seul\n"
        "CONTENU : description factuelle (ensembles ou variables nommés, légendes, colonnes, nombre de lignes)\n"
        f"FORMULES : une formule par ligne. {_NOTATION}\n"
        "IDEE CLE : la notion travaillée, en une phrase.\n"
        f"{_REGLES}"
    ),
    "maths_qcm": (
        "Tu analyses une image extraite d'un cours ou d'un TD de mathématiques. Ton résumé sera lu par "
        "un enseignant qui doit en tirer un QCM : il doit contenir tout le contenu utile, sans rien inventer.\n"
        "Réponds avec ces sections :\n"
        "TYPE ET ETAT : (vierge, complété, énoncé seul)\n"
        f"TRANSCRIPTION : texte et formules recopiés fidèlement. {_NOTATION}\n"
        "DESCRIPTION : éléments graphiques visibles, sans interprétation\n"
        "NOTION : la notion enseignée, en une phrase.\n"
        f"{_REGLES}"
    ),
}

_CTX_ACTUEL = "\nContexte textuel associé : {context}"
_CTX_NEUTRE = (
    "\n\nTexte qui précède l'image dans le document (indicatif, peut être incomplet ou déformé). "
    "Décris UNIQUEMENT ce que montre l'image ; n'utilise ce texte que pour reconnaître le sujet :\n{context}"
)


def build_prompt(name: str, context: str = "") -> str:
    prompt = PROMPTS[name]
    if context:
        tpl = _CTX_ACTUEL if name == "actuel" else _CTX_NEUTRE
        prompt += tpl.format(context=context[-300:])
    return prompt