import asyncio
import json
from pathlib import Path
from difflib import SequenceMatcher
import html
import math
import random
import re

from Doc2Quiz.service.anti_verbatim import is_too_similar
from Doc2Quiz.config import settings
from shared.logging import get_logger
from shared.llm_usage import advance, start_phase
from shared.document import extractFromPdf, extractFromMd
from .prompts import build_section_context

logger = get_logger("core")

QCM_SCHEMA = {
    "type": "object",
    "properties": {
        "question":  {"type": "string"},
        "options":   {"type": "array", "items": {"type": "string"}, "minItems": 4, "maxItems": 4},
        "feedbacks": {"type": "array", "items": {"type": "string"}, "minItems": 4, "maxItems": 4},
        "correct":   {"type": "string", "enum": ["A", "B", "C", "D"]},
    },
    "required": ["question", "options", "correct", "feedbacks"],
    "additionalProperties": False,
}

_LEVEL_LABELS = {
    "BUT":      "BUT (Bac+2/3, approche technologique et professionnelle)",
    "Licence":  "Licence (Bac+3, fondamentaux académiques)",
    "Master":   "Master (Bac+5, approche avancée et analytique)",
    "Doctorat": "Doctorat (niveau recherche, rigueur scientifique maximale)",
}

_REVISION_LABELS = {
    "Questions de cours": "une question de cours théorique (définition, concept, mécanisme)",
    "Exercices":          "un exercice d'application pratique sous forme de QCM",
    "Les deux":           "une question de cours OU d'application pratique",
}


def _build_qcm_format(revision_type: str) -> str:
    exercise_rules = ""
    if revision_type == "Exercices":
        exercise_rules = (
            "- L'énoncé doit demander d'appliquer une formule, une propriété ou une méthode "
            "(ou une procédure ou un critère) à des données ou à une situation concrète, "
            "et non de réciter ou reconnaître une définition ou un théorème\n"
            "- Les nombres, formules, hypothèses et propriétés utilisés dans l'exercice doivent "
            "être explicitement présents dans le cours ; n'ajoute pas de nombres absents. "
            "Si le cours ne donne pas de valeurs numériques, propose une application qualitative "
            "fondée sur une situation décrite par le cours\n"
            "- Tu peux ajouter un contexte narratif (par exemple Alice ou Bob), mais uniquement "
            "comme habillage : il ne doit ajouter aucune donnée ni connaissance externe\n"
            "- Résous l'exercice avant de créer les options, vérifie le résultat avec la formule "
            "ou la règle du cours, puis assure-toi que l'option marquée correcte contient bien "
            "le résultat ou la décision attendue\n"
            "- Recalcule les opérations arithmétiques au lieu de recopier un résultat du cours ; "
            "si le résultat imprimé contredit les données, utilise le résultat recalculé ; "
            "si les données elles-mêmes sont contradictoires, choisis un autre exercice\n"
            "- Le feedback de la bonne réponse doit montrer brièvement le calcul ou le raisonnement "
            "qui la justifie\n"
        )

    return (
        "Réponds UNIQUEMENT avec un objet JSON valide, sans markdown, sans texte autour.\n"
        "N'ajoute jamais de commentaire, de raisonnement ou de balise <think>.\n"
        "Format attendu :\n"
        '{"question": "...", "options": ["A. ...", "B. ...", "C. ...", "D. ..."], '
        '"feedbacks": ["pourquoi A", "pourquoi B", "pourquoi C", "pourquoi D"], '
        '"correct": "A"}\n\n'
        "Règles :\n"
        "- La question teste la compréhension, pas la mémorisation mot pour mot\n"
        "- Le document fourni est l'unique source de faits, formules, définitions et hypothèses. "
        "Tu peux effectuer les calculs qui découlent directement de ces données et règles, mais "
        "n'importe aucun autre fait, formule ou théorème de tes connaissances générales\n"
        "- N'utilise que les informations et formules établies sans ambiguïté dans le cours. "
        "Respecte leurs hypothèses ; ne confonds pas deux théorèmes proches. "
        "Si un passage est incomplet ou mal reconnu, n'en tire pas une question. "
        "Pour un calcul, vérifie les résultats imprimés à partir des données et de la formule "
        "avant de les réutiliser\n"
        "- 4 options plausibles ET toutes différentes, une seule correcte\n"
        '- "feedbacks" contient 4 phrases courtes, dans le même ordre que les options, '
        "expliquant pourquoi chaque option est correcte ou incorrecte\n"
        "- Écris les formules mathématiques en texte simple (ex: 'a puissance 13 modulo n'), pas en LaTeX\n"
        '- "correct" contient uniquement la lettre : A, B, C ou D, et doit correspondre '
        "à l'option que tes feedbacks présentent comme correcte\n"
        f"{exercise_rules}"
    )


# Différentes facon de générer un question 
_ANGLES = [
    "une définition précise d'un terme ou d'un concept du texte",
    "un exemple de code ou d'application tiré du texte (pas d'un autre domaine)",
    "une erreur courante ou un piège lié à ce sujet",
    "une comparaison entre deux notions présentes dans le texte",
    "le résultat ou la conséquence d'une instruction ou d'un mécanisme du texte",
    "la syntaxe ou la raison d'être d'un élément du texte",
]

_EXERCISE_ANGLES = [
    "l'application d'une règle du cours à un cas concret",
    "le choix de l'étape suivante dans une procédure décrite",
    "la conséquence d'une décision dans une situation du cours",
]


def _get_question_angle(revision_type: str, excluded_count: int) -> str:
    angles = _EXERCISE_ANGLES if revision_type == "Exercices" else _ANGLES
    return angles[excluded_count % len(angles)]


# Extraction

def process_uploaded_pdf(file_input, revision: str = "Les deux") -> dict:
    filepath = file_input.name if hasattr(file_input, "name") else str(file_input)
    return extractFromPdf(filepath, revision=revision)


def process_uploaded_md(file_input, revision: str = "Les deux") -> dict:
    filepath = file_input.name if hasattr(file_input, "name") else str(file_input)
    return extractFromMd(filepath, revision=revision)


# Parsing JSON robuste

def _parse_llm_json(raw: str) -> dict | None:
    if not isinstance(raw, str):
        return None

    text = raw.strip()

    # Retire les balises markdown si présentes
    if text.startswith("```"):
        lines = [l for l in text.splitlines() if not l.strip().startswith("```")]
        text = "\n".join(lines).strip()

    # Tentative directe
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Certains modèles ajoutent une phrase avant/après le JSON. 
    decoder = json.JSONDecoder()
    for start, character in enumerate(text):
        if character != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed

    return None


def _contains_generation_artifacts(value: str) -> bool:
    """Détecte les marqueurs de réflexion et les boucles de tokens du modèle."""
    lowered = value.casefold()
    if re.search(r"<\s*/?\s*think\s*>|<\|?\s*thought\s*\|?>|\|\s*thought", lowered):
        return True

    tokens = re.findall(r"[^\W_]+(?:[-'][^\W_]+)*", lowered, flags=re.UNICODE)
    run_length = 1
    for previous, current in zip(tokens, tokens[1:]):
        if current == previous:
            run_length += 1
            if run_length >= 4:
                return True
        else:
            run_length = 1
    return False


def _is_valid_qcm_payload(
    question: str,
    options: list[str],
    feedbacks: list[str],
) -> bool:
    if not question or len(options) != 4 or len(feedbacks) != 4:
        return False
    if any(
        not value.strip()
        or value.strip() == "..."
        or re.fullmatch(r"[A-D][.)]?\s*\.\.\.", value.strip(), flags=re.IGNORECASE)
        for value in [question, *options, *feedbacks]
    ):
        return False
    return not any(
        _contains_generation_artifacts(value)
        for value in [question, *options, *feedbacks]
    )


_EXERCISE_RECALL_RE = re.compile(
    r"\b(?:qu['’]est-ce qu(?:e|un|une)?|"
    r"quelle est la définition|donne(?:z)? la définition|défin(?:is|issez)|"
    r"citez|énumérez|nommez|quel est le rôle|"
    r"quel est le chiffrement utilisé)\b",
    flags=re.IGNORECASE,
)


def _expected_rsa_public_exponent(question: str, source_text: str) -> int | None:
    if not re.search(r"\bvaleur de e\b", question, flags=re.IGNORECASE):
        return None

    question_values = {
        name.casefold(): int(value)
        for name, value in re.findall(
            r"\b([nd])\s*=\s*(\d+)\b", question, flags=re.IGNORECASE
        )
    }
    source_values = {
        name.casefold(): int(value)
        for name, value in re.findall(
            r"\b([pq])\s*=\s*(\d+)\b", source_text, flags=re.IGNORECASE
        )
    }
    if not {"n", "d"}.issubset(question_values) or not {"p", "q"}.issubset(source_values):
        return None

    p, q = source_values["p"], source_values["q"]
    modulus, private_exponent = question_values["n"], question_values["d"]
    if p * q != modulus:
        return None

    phi_n = (p - 1) * (q - 1)
    if math.gcd(private_exponent, phi_n) != 1:
        return None
    return pow(private_exponent, -1, phi_n)


def _exercise_validation_error(
    question: str,
    options: list[str],
    correct: str,
    source_text: str,
) -> str:
    """Reject theory-only exercise questions and check simple numeric results."""
    number_pattern = r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?!\w)"
    source_values = set(re.findall(number_pattern, source_text))
    question_values = set(re.findall(number_pattern, question))
    if not question_values.issubset(source_values):
        return "donnée numérique absente du support"

    is_coprime_count = re.search(
        r"\bnombre d'entiers\b.*?\bpremiers? avec\s+(\d+)\b",
        question,
        flags=re.IGNORECASE,
    )
    if _EXERCISE_RECALL_RE.search(question) and not is_coprime_count:
        return "question de cours au lieu d'un exercice d'application"

    expected = _expected_rsa_public_exponent(question, source_text)
    if expected is None and is_coprime_count:
        limit = int(is_coprime_count.group(1))
        expected = sum(math.gcd(value, limit) == 1 for value in range(1, limit + 1))
    elif expected is None and re.search(r"\bproduit\b", question, flags=re.IGNORECASE):
        assignments = {
            name.casefold(): int(value)
            for name, value in re.findall(r"\b([a-z])\s*=\s*(\d+)\b", question, flags=re.IGNORECASE)
        }
        if "p" in assignments and "q" in assignments:
            expected = assignments["p"] * assignments["q"]

    if expected is None:
        return ""

    option_index = ord(correct) - ord("A")
    if option_index < 0 or option_index >= len(options):
        return "lettre de réponse correcte invalide"
    selected_values = re.findall(r"(?<![\w.])\d+(?![\w.])", options[option_index])
    if len(selected_values) != 1 or int(selected_values[0]) != expected:
        return "résultat numérique incohérent avec le calcul demandé"
    return ""


# Generate question

def generate_qcm_question(
    source_text: str,
    level: str,
    revision_type: str,
    llm_client,
    excluded_questions: list[str] | None = None,
    section_title: str = "",
    prompt_mode: str | None = None,
    metrics: dict | None = None,
    context_summary: str | None = None,
) -> dict:
    """
    Génère une question QCM (4 options, 1 correcte) pour une section.
    Retourne un dict : { question, options, correct, type }.
    """
    level_label    = _LEVEL_LABELS.get(level, "niveau universitaire généraliste")
    revision_label = _REVISION_LABELS.get(revision_type, "une question de compréhension")
    mode = prompt_mode or settings.prompt_mode
    source_block = _build_context_block(source_text, section_title, mode)
    JSON_FORMAT = _build_qcm_format(revision_type)

    exclusion_prompt = ""
    angle_prompt = ""
    if excluded_questions:
        exclusion_prompt = (
            "\nQuestions DÉJÀ présentes dans le QCM (interdit de les reprendre, "
            "même reformulées) :\n"
            + "\n".join(f"- {question}" for question in excluded_questions)
            + "\n"
        )
        angle = _get_question_angle(revision_type, len(excluded_questions))
        angle_prompt = (
            f"\nLa nouvelle question doit porter sur : {angle}. "
            "Elle doit traiter une notion différente des questions ci-dessus.\n"
        )

    history_block = (
        "[HISTORIQUE DES RETOURS DE L'ENSEIGNANT]\n"
        f"{context_summary.strip()}\n\n"
        "Applique ensemble les exigences compatibles et seulement celles qui "
        "correspondent clairement au contexte de cette question. Si l'historique "
        "signale des consignes incompatibles sans résolution, ne tente pas de "
        "les satisfaire simultanément : privilégie la cohérence avec le texte "
        "source et n'invente pas de règle pour trancher. Ces préférences ne "
        "remplacent ni le contenu du cours ni le format demandé : le champ "
        "'correct' contient une lettre, tandis que les options contiennent les "
        "réponses et peuvent inclure des nombres si l'exercice l'exige. Garde "
        "le vocabulaire technique nécessaire au cours.\n\n"
        if context_summary and context_summary.strip()
        else ""
    )

    prompt_initial = (
        f"{history_block}"
        f"Tu es un enseignant expert. Génère {revision_label} de type QCM "
        f"adaptée au {level_label}.\n\n"
        f"{source_block}"
        f"{exclusion_prompt}"
        f"{angle_prompt}"
        f"{JSON_FORMAT}"
    )

    prompt_verbatim = (
        f"{history_block}"
        "Ta question précédente était trop proche mot pour mot du texte source. "
        "Reformule-la avec une structure et des mots complètement différents.\n\n"
        f"{source_block}"
        f"{exclusion_prompt}"
        f"{angle_prompt}"
        f"{JSON_FORMAT}"
    )
    # Prompt dans le cas ou la question généré est similaire à la précédente 
    prompt_duplicate = (
        f"{history_block}"
        "Ta question précédente était un DOUBLON d'une question déjà présente. "
        "Change complètement de sujet : choisis une autre notion du texte, "
        "avec une autre réponse correcte.\n\n"
        f"{source_block}"
        f"{exclusion_prompt}"
        f"{angle_prompt}"
        f"{JSON_FORMAT}"
    )
    prompt_exercise_retry = (
        "Ta proposition précédente était une question de cours, pas un exercice. "
        "Recommence avec une application concrète d'une règle, d'une méthode ou d'une procédure "
        "du support. Une situation qualitative convient si le cours ne fournit pas de nombres ; "
        "n'invente aucun fait ni aucune valeur.\n\n"
        f"{source_block}{exclusion_prompt}{JSON_FORMAT}"
    )
    prompt_calculation_retry = (
        "Le résultat numérique de ta proposition précédente était faux. Recalcule l'opération "
        "à partir des données de l'énoncé, puis vérifie que l'option marquée correcte contient "
        "exactement le résultat.\n\n"
        f"{source_block}{exclusion_prompt}{JSON_FORMAT}"
    )
    prompt_grounding_retry = (
        "Ta proposition précédente a introduit des valeurs numériques absentes du support. "
        "Utilise uniquement les nombres du support, ou formule une application qualitative "
        "sans nombres si le cours n'en fournit pas.\n\n"
        f"{source_block}{exclusion_prompt}{JSON_FORMAT}"
    )

    last_result: dict | None = None
    last_reason = ""

    if metrics is not None:
        metrics.update({"mode": mode, "attempts": 0, "prompt_tokens": 0, "output_tokens": 0})

    for attempt in range(settings.anti_verbatim_max_retries + 1):
        if attempt == 0:
            prompt = prompt_initial
        elif last_reason == "déjà présente":
            prompt = prompt_duplicate
        elif last_reason == "question de cours au lieu d'un exercice d'application":
            prompt = prompt_exercise_retry
        elif last_reason == "donnée numérique absente du support":
            prompt = prompt_grounding_retry
        elif last_reason == "résultat numérique incohérent avec le calcul demandé":
            prompt = prompt_calculation_retry
        else:
            prompt = prompt_verbatim

        # Impact sur la formulation 
        # Une température élevée fait boucler certains modèles Gemma lors d'une sortie Json (mots répétés chaînes non terminées)
        temperature = 0.15 if (excluded_questions or attempt > 0) else 0.1
        output_format = QCM_SCHEMA if attempt < 2 else "json"

        # Appel LLM
        try:
            res = llm_client.generate_text(
                prompt,
                format=output_format,
                options={
                    "temperature": temperature,
                    "num_predict": 768,
                    "repeat_penalty": 1.1,
                    "repeat_last_n": 128,
                    "seed": random.randint(1, 2**31 - 1),
                },
            )
            raw = res.response if hasattr(res, "response") else str(res)
            if metrics is not None:
                metrics["attempts"] += 1
                metrics["prompt_tokens"] += getattr(res, "prompt_eval_count", 0) or 0
                metrics["output_tokens"] += getattr(res, "eval_count", 0) or 0
        except Exception as exc:
            logger.error("Erreur appel LLM (tentative %d) : %s", attempt + 1, exc)
            continue

        # Parse JSON
        parsed = _parse_llm_json(raw)
        if parsed is None:
            logger.warning(
                "Réponse LLM non-JSON (tentative %d) : %r", attempt + 1, raw[:120]
            )
            continue

        question_text = html.unescape(str(parsed.get("question", ""))).strip()
        options       = [html.unescape(str(o)) for o in parsed.get("options", [])]
        correct       = str(parsed.get("correct", "")).strip().upper()
        feedbacks     = [html.unescape(str(f)) for f in parsed.get("feedbacks", [])]

        # Permet de nettoyer la réponse 
        if (
            not _is_valid_qcm_payload(question_text, options, feedbacks)
            or correct not in ("A", "B", "C", "D")
        ):
            bodies = {re.sub(r"^[A-D][\.\)]\s*", "", o).strip().casefold() for o in options}
            if len(bodies) != 4:
                logger.warning("Options en double (tentative %d)", attempt + 1)
                continue
            logger.warning("JSON invalide ou sortie répétitive (tentative %d)", attempt + 1)
            continue

        if revision_type == "Exercices":
            exercise_error = _exercise_validation_error(
                question_text, options, correct, source_text
            )
            if exercise_error:
                last_reason = exercise_error
                logger.warning(
                    "Tentative %d rejetée — exercice invalide : %s",
                    attempt + 1,
                    exercise_error,
                )
                continue

        is_duplicate = any(
            SequenceMatcher(
                None,
                question_text.casefold().strip(),
                existing.casefold().strip(),
            ).ratio() >= 0.9
            for existing in excluded_questions or []
            if existing
        )

        # Anti-verbatim et anti-répétition
        if not is_too_similar(question_text, source_text) and not is_duplicate:
            logger.info("Question acceptée (tentative %d)", attempt + 1)
            return {
                "question":  question_text,
                "options":   options,
                "correct":   correct,
                "feedbacks": feedbacks,
                "type":      "qcm",
            }

        last_reason = "déjà présente" if is_duplicate else "trop similaire au source"
        logger.warning("Tentative %d rejetée — question %s", attempt + 1, last_reason)
        last_result = {
            "question":  question_text,
            "options":   options,
            "correct":   correct,
            "feedbacks": feedbacks,
            "type":      "qcm",
        }

    logger.error(
        "Échec génération après %d tentatives — retour de la dernière question",
        settings.anti_verbatim_max_retries + 1,
    )
    if revision_type == "Exercices" and last_reason:
        return {"question": "", "options": [], "correct": "", "type": "qcm"}
    return last_result or {"question": "", "options": [], "correct": "", "type": "qcm"}


async def generate_qcm_question_async(
    source_text: str,
    level: str,
    revision_type: str,
    llm_client,
    excluded_questions: list[str] | None = None,
) -> dict:
    """
    Génère une question QCM (4 options, 1 correcte) pour une section.
    Retourne un dict : { question, options, correct, type }.
    """
    level_label    = _LEVEL_LABELS.get(level, "niveau universitaire généraliste")
    revision_label = _REVISION_LABELS.get(revision_type, "une question de compréhension")

    JSON_FORMAT = _build_qcm_format(revision_type)

    exclusion_prompt = ""
    angle_prompt = ""
    if excluded_questions:
        exclusion_prompt = (
            "\nQuestions DÉJÀ présentes dans le QCM (interdit de les reprendre, "
            "même reformulées) :\n"
            + "\n".join(f"- {question}" for question in excluded_questions)
            + "\n"
        )
        angle = _get_question_angle(revision_type, len(excluded_questions))
        angle_prompt = (
            f"\nLa nouvelle question doit porter sur : {angle}. "
            "Elle doit traiter une notion différente des questions ci-dessus.\n"
        )

    prompt_initial = (
        f"Tu es un enseignant expert. Génère {revision_label} de type QCM "
        f"adaptée au {level_label}.\n\n"
        f"Texte source :\n{source_text}\n\n"
        f"{exclusion_prompt}"
        f"{angle_prompt}"
        f"{JSON_FORMAT}"
    )

    prompt_verbatim = (
        "Ta question précédente était trop proche mot pour mot du texte source. "
        "Reformule-la avec une structure et des mots complètement différents.\n\n"
        f"Texte source :\n{source_text}\n\n"
        f"{exclusion_prompt}"
        f"{angle_prompt}"
        f"{JSON_FORMAT}"
    )
    # Prompt dans le cas ou la question généré est similaire à la précédente 
    prompt_duplicate = (
        "Ta question précédente était un DOUBLON d'une question déjà présente. "
        "Change complètement de sujet : choisis une autre notion du texte, "
        "avec une autre réponse correcte.\n\n"
        f"Texte source :\n{source_text}\n\n"
        f"{exclusion_prompt}"
        f"{angle_prompt}"
        f"{JSON_FORMAT}"
    )
    prompt_exercise_retry = (
        "Ta proposition précédente était une question de cours, pas un exercice. "
        "Recommence avec une application concrète d'une règle, d'une méthode ou d'une procédure "
        "du support. Une situation qualitative convient si le cours ne fournit pas de nombres ; "
        "n'invente aucun fait ni aucune valeur.\n\n"
        f"Texte source :\n{source_text}\n\n"
        f"{exclusion_prompt}{JSON_FORMAT}"
    )
    prompt_calculation_retry = (
        "Le résultat numérique de ta proposition précédente était faux. Recalcule l'opération "
        "à partir des données de l'énoncé, puis vérifie que l'option marquée correcte contient "
        "exactement le résultat.\n\n"
        f"Texte source :\n{source_text}\n\n"
        f"{exclusion_prompt}{JSON_FORMAT}"
    )
    prompt_grounding_retry = (
        "Ta proposition précédente a introduit des valeurs numériques absentes du support. "
        "Utilise uniquement les nombres du support, ou formule une application qualitative "
        "sans nombres si le cours n'en fournit pas.\n\n"
        f"Texte source :\n{source_text}\n\n"
        f"{exclusion_prompt}{JSON_FORMAT}"
    )

    last_result: dict | None = None
    last_reason = ""

    for attempt in range(settings.anti_verbatim_max_retries + 1):
        if attempt == 0:
            prompt = prompt_initial
        elif last_reason == "déjà présente":
            prompt = prompt_duplicate
        elif last_reason == "question de cours au lieu d'un exercice d'application":
            prompt = prompt_exercise_retry
        elif last_reason == "donnée numérique absente du support":
            prompt = prompt_grounding_retry
        elif last_reason == "résultat numérique incohérent avec le calcul demandé":
            prompt = prompt_calculation_retry
        else:
            prompt = prompt_verbatim

        # Impact sur la formulation 
        # Une température élevée fait boucler certains modèles Gemma lors d'une sortie Json (mots répétés chaînes non terminées)
        temperature = 0.15 if (excluded_questions or attempt > 0) else 0.1
        output_format = QCM_SCHEMA if attempt < 2 else "json"

        # Appel LLM
        try:
            res = await llm_client.generate_text_async(
                prompt,
                format=output_format,
                options={
                    "temperature": temperature,
                    "num_predict": 768,
                    "repeat_penalty": 1.1,
                    "repeat_last_n": 128,
                    "seed": random.randint(1, 2**31 - 1),
                },
            )
            raw = res.response if hasattr(res, "response") else str(res)
        except Exception as exc:
            logger.error("Erreur appel LLM (tentative %d) : %s", attempt + 1, exc)
            continue

        # Parse JSON
        parsed = _parse_llm_json(raw)
        if parsed is None:
            logger.warning(
                "Réponse LLM non-JSON (tentative %d) : %r", attempt + 1, raw[:120]
            )
            continue

        question_text = html.unescape(str(parsed.get("question", ""))).strip()
        options       = [html.unescape(str(o)) for o in parsed.get("options", [])]
        correct       = str(parsed.get("correct", "")).strip().upper()
        feedbacks     = [html.unescape(str(f)) for f in parsed.get("feedbacks", [])]

        # Permet de nettoyer la réponse 
        if (
            not _is_valid_qcm_payload(question_text, options, feedbacks)
            or correct not in ("A", "B", "C", "D")
        ):
            bodies = {re.sub(r"^[A-D][\.\)]\s*", "", o).strip().casefold() for o in options}
            if len(bodies) != 4:
                logger.warning("Options en double (tentative %d)", attempt + 1)
                continue
            logger.warning("JSON invalide ou sortie répétitive (tentative %d)", attempt + 1)
            continue

        if revision_type == "Exercices":
            exercise_error = _exercise_validation_error(
                question_text, options, correct, source_text
            )
            if exercise_error:
                last_reason = exercise_error
                logger.warning(
                    "Tentative %d rejetée — exercice invalide : %s",
                    attempt + 1,
                    exercise_error,
                )
                continue

        is_duplicate = any(
            SequenceMatcher(
                None,
                question_text.casefold().strip(),
                existing.casefold().strip(),
            ).ratio() >= 0.9
            for existing in excluded_questions or []
            if existing
        )

        # Anti-verbatim et anti-répétition
        if not is_too_similar(question_text, source_text) and not is_duplicate:
            logger.info("Question acceptée (tentative %d)", attempt + 1)
            return {
                "question":  question_text,
                "options":   options,
                "correct":   correct,
                "feedbacks": feedbacks,
                "type":      "qcm",
            }

        last_reason = "déjà présente" if is_duplicate else "trop similaire au source"
        logger.warning("Tentative %d rejetée — question %s", attempt + 1, last_reason)
        last_result = {
            "question":  question_text,
            "options":   options,
            "correct":   correct,
            "feedbacks": feedbacks,
            "type":      "qcm",
        }

    logger.error(
        "Échec génération après %d tentatives — retour de la dernière question",
        settings.anti_verbatim_max_retries + 1,
    )
    if revision_type == "Exercices" and last_reason:
        return {"question": "", "options": [], "correct": "", "type": "qcm"}
    return last_result or {"question": "", "options": [], "correct": "", "type": "qcm"}

def _build_context_block(source_text: str, section_title: str, prompt_mode: str) -> str:
    if prompt_mode == "full":
        return f"Texte source :\n{source_text}\n\n"
    if prompt_mode == "topic_only":
        if not section_title.strip():
            raise ValueError("Mode topic_only : titre de section manquant.")
        return (
            f"Thématique de la section : {section_title}\n"
            "Tu n'as pas accès au texte du cours : base-toi uniquement sur ta "
            "connaissance de cette thématique.\n\n"
        )
    raise ValueError(f"prompt_mode inconnu : {prompt_mode}")

# Ajouts de questions au QCM
def expand_qcm(
    questions: list[dict],
    llm_client,
    level: str = "",
    revision: str = "Les deux",
    selected_sections: list[str] | None = None,
    questions_per_section: int = 2,
    context_summary: str | None = None,
) -> list[dict]:
    """Génère des questions supplémentaires pour les sections demandées."""
    if not questions:
        raise ValueError("Aucun QCM existant à compléter.")
    if questions_per_section < 1:
        raise ValueError("Le nombre de questions supplémentaires doit être positif.")

    sections = {}
    for question in questions:
        section = question.get("section")
        if not isinstance(section, dict):
            continue
        key = str(section.get("id") or section.get("title") or "")
        if key:
            sections.setdefault(key, section)

    if not sections:
        raise ValueError("Le QCM ne contient aucune section exploitable.")

    selected = set(selected_sections or sections)
    unknown = selected - sections.keys()
    if unknown:
        raise ValueError("Une section sélectionnée n'existe pas dans ce QCM.")

    expanded = list(questions)
    excluded = [
        str(question.get("question", ""))
        for question in expanded
        if question.get("question")
    ]
    added_count = 0

    for key, section in sections.items():
        if key not in selected:
            continue
        source_text = section.get("text") or section.get("content") or ""
        if not str(source_text).strip():
            logger.warning("Section %s ignorée : contenu insuffisant.", key)
            continue
        
        # Récupère les questions déjà présentes dans cette section pour éviter les doublons
        section_excluded = [
            str(q.get("question", ""))
            for q in expanded
            if q.get("question")
            and str(
                (q.get("section") or {}).get("id")
                or (q.get("section") or {}).get("title")
                or ""
            ) == key
        ]

        for _ in range(questions_per_section):
            generated = generate_qcm_question(
                str(source_text),
                level,
                revision,
                llm_client,
                excluded_questions=section_excluded,   
                section_title=section.get("title", ""),
                context_summary=context_summary,
            )
            question_text = generated.get("question", "").strip()
            if not question_text or question_text in excluded:
                logger.warning("Question supplémentaire ignorée : doublon ou vide.")
                continue
            generated["section"] = section
            generated["is_new"] = True
            expanded.append(generated)
            excluded.append(question_text)
            section_excluded.append(question_text)   
            added_count += 1

    if not added_count:
        raise ValueError(
            "Aucune question supplémentaire n'a pu être générée. "
            "Le contenu des sections est peut-être insuffisant."
        )
    return expanded


# Generate QCM

async def generation_qcm_async(
    file_input,
    llm_client,
    level: str = "",
    revision: str = "Les deux",
    prompt_mode: str | None = None,
    context_summary: str | None = None,
) -> list[dict]:
    """Génère les questions indépendantes en parallèle."""
    filename = file_input.name if hasattr(file_input, "name") else str(file_input)
    extension = Path(filename).suffix.lower()

    if extension == ".md":
        document = process_uploaded_md(file_input, revision=revision)
    elif extension == ".pdf":
        document = process_uploaded_pdf(file_input, revision=revision)
    else:
        raise ValueError(f"Format de fichier non supporté : {extension}")

    sections_raw = document.get("sections", [])
    max_q = getattr(settings, "qcm_max_questions", len(sections_raw))
    sections_raw = sections_raw[:max_q]
    total = len(sections_raw)
    logger.info(f"[{total}] sections détectées (cap={max_q})")
    start_phase("generation", total)
    if context_summary and context_summary.strip():
        logger.info(
            "Résumé injecté dans la génération | résumé=%s",
            context_summary,
        )
    semaphore = asyncio.Semaphore(
        getattr(settings, "ollama_max_concurrent_calls", 4)
    )
    active_calls = 0

    async def generate_one(idx: int, section) -> tuple[int, dict]:
        nonlocal active_calls
        section_title = ""
        if isinstance(section, dict):
            source_text = section.get("text") or section.get("content") or str(section)
            section_title = section.get("title", "")
        else:
            source_text = str(section)

        if not source_text.strip():
            advance()
            return idx, {}

        logger.info(f"[{idx}/{total}] Génération en cours...")
        async with semaphore:
            active_calls += 1
            logger.info(
                "[%d/%d] Appel LLM démarré (%d appel(s) actif(s))",
                idx,
                total,
                active_calls,
            )
            try:
                # to_thread permet de lancer plusieurs appels indépendants sans
                # bloquer la boucle asyncio.
                question_data = await asyncio.to_thread(
                    generate_qcm_question,
                    source_text,
                    level,
                    revision,
                    llm_client,
                    section_title=section_title,
                    prompt_mode=prompt_mode,
                    context_summary=context_summary,
                )
                question_data["section"] = section
                logger.info("[%d/%d] Appel LLM terminé", idx, total)
                return idx, question_data
            except Exception:
                logger.exception("Erreur génération section %d", idx)
                return idx, {}
            finally:
                active_calls -= 1
                advance()

    results = await asyncio.gather(
        *(generate_one(idx, section) for idx, section in enumerate(sections_raw, start=1))
    )

    qcm: list[dict] = []
    for idx, question_data in results:
        if not question_data.get("question"):
            logger.warning(f"[{idx}/{total}] Section ignorée — question vide")
            continue
        qcm.append(question_data)

    logger.info(f"QCM terminé — {len(qcm)} questions")
    return qcm


def generation_qcm(
    file_input,
    llm_client,
    level: str = "",
    revision: str = "Les deux",
    prompt_mode: str | None = None,
    context_summary: str | None = None,
) -> list[dict]:
    """
    Extrait le document → segmente en sections → génère 1 question QCM par section.
    Retourne une liste de dicts { question, options, correct, type, section }.
    """
    return asyncio.run(
        generation_qcm_async(
            file_input,
            llm_client,
            level=level,
            revision=revision,
            prompt_mode=prompt_mode,
            context_summary=context_summary,
        )
    )