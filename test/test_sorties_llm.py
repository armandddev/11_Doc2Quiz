import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from Doc2Quiz.ollama_client import OllamaWrapper
from Doc2Quiz.service.core import _exercise_validation_error, generate_qcm_question
from shared.document.models import Section
from shared.document.segmentation import segment_text, _chunk_text
from shared.document import extraction


class FakeLLM:

    def __init__(self, response: str):
        self.response = response
        self.calls = 0
        self.prompts = []

    def generate_text(self, prompt, **kwargs):
        self.calls += 1
        self.prompts.append(prompt)
        return SimpleNamespace(response=self.response)


def test_segmentation_fait_un_appel_par_chunk():
    text = "Notion de cours. " * 400  # ~6800 caractères
    llm = FakeLLM('["Notion de cours"]')
    segment_text(text, [], llm_client=llm)
    nb_chunks = len(_chunk_text(text))
    print(f"\n[US-38] segmentation : {llm.calls} appel(s) pour {nb_chunks} chunk(s)")
    assert llm.calls == nb_chunks


def test_bug_section_sans_champs_obligatoires():
    with pytest.raises(TypeError):
        Section(**{"title": "a", "text": "b"})


def test_detection_llm_telle_que_concue_coute_1_appel_par_section(monkeypatch):
    """AVANT : si le bug était corrigé en gardant le LLM, 1 appel par section."""
    from Doc2Quiz.ollama_client.ollama_wrapper import OllamaWrapper
    from shared.document.detection import detection_section_displine

    appels = []

    def faux_generate(self, prompt, **kwargs):
        appels.append(prompt)
        return SimpleNamespace(response='{"discipline": "maths", "content_type": "calcul"}')

    monkeypatch.setattr(OllamaWrapper, "generate_text", faux_generate)
    sections = [{"title": f"S{i}", "text": f"Texte {i}"} for i in range(4)]
    for s in sections:
        detection_section_displine(extraction._to_section(s))

    print(f"\n[US-38] détection LLM : {len(appels)} appel(s) pour {len(sections)} sections")
    assert len(appels) == len(sections)


def test_detection_heuristique_0_appel_llm(monkeypatch):
    """APRÈS : content_type renseigné, 0 appel LLM."""
    from Doc2Quiz.ollama_client.ollama_wrapper import OllamaWrapper

    appels = []
    monkeypatch.setattr(
        OllamaWrapper, "generate_text",
        lambda self, prompt, **kw: appels.append(prompt) or SimpleNamespace(response="{}"),
    )
    sections = [
        {"title": "S0", "text": "Calculez la vitesse : 84 / 7 = 12 m/s."},
        {"title": "S1", "text": "Définissez la vitesse moyenne."},
        {"title": "S2", "text": "Un algorithme est une suite finie d'instructions."},
        {"title": "S3", "text": "Résolvez 3x² - 5x - 7 = 0."},
    ]
    resultat = extraction._detect_sections(sections)

    print(f"\n[US-38] détection heuristique : {len(appels)} appel(s) pour {len(sections)} sections")
    assert len(appels) == 0
    assert all("content_type" in s for s in resultat)


def test_summarize_text_n_a_aucun_appelant():
    src = Path(__file__).resolve().parents[2] / "src"
    appelants = []
    for f in src.rglob("*.py"):
        if f.name in ("summary.py", "__init__.py"):
            continue
        for n, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"summarize_text\s*\(", ligne):
                appelants.append(f"{f.name}:{n}")
    print(f"\n[US-38] summarize_text : {len(appelants)} appelant(s)")
    assert appelants == []


def test_generation_sans_resume_dans_le_prompt():
    reponse = (
        '{"question": "Quel est le rôle de la dérivation ?", '
        '"options": ["A. Mesurer une variation", "B. Trier des données", '
        '"C. Compresser un fichier", "D. Chiffrer un message"], '
        '"feedbacks": ["ok", "non", "non", "non"], "correct": "A"}'
    )
    llm = FakeLLM(reponse)
    generate_qcm_question("La dérivée mesure la variation d'une fonction.", "BUT", "Les deux", llm)

    print(f"\n[US-38] génération : {llm.calls} appel(s) pour 1 question")
    assert llm.calls == 1
    prompt = llm.prompts[0].lower()
    assert "résumé" not in prompt and "summary" not in prompt


@pytest.mark.integration
def test_exercice_non_numerique_est_accepte_des_le_premier_essai():
    client = OllamaWrapper(timeout_s=600.0, max_retries=1)
    if not client.is_server_running():
        pytest.skip(f"Serveur Ollama inaccessible : {client.base_url}")

    source = (
        "La procédure vérifie un critère. Si celui-ci n'est pas satisfait, "
        "elle passe à l'étape suivante."
    )
    metrics = {}
    result = generate_qcm_question(
        source,
        "BUT",
        "Exercices",
        client,
        context_summary=(
            "Les réponses doivent être des lettres, pas des chiffres.\n"
            "Les réponses ne doivent pas être des valeurs numériques."
        ),
        metrics=metrics,
    )

    assert metrics["attempts"] == 1
    assert result["question"]
    assert not re.search(r"\d", result["question"])
    assert len(result["options"]) == 4
    assert result["correct"] in {"A", "B", "C", "D"}


def test_exercice_rejette_un_produit_faux_et_accepte_le_bon_resultat():
    question = (
        "Alice et Bob ont choisi p=11 et q=13. Quel est le produit n de ces deux nombres ?"
    )
    source = (
        "Pour le RSA, n est le produit des nombres premiers p et q. "
        "L'exemple utilise p=11 et q=13."
    )
    wrong_options = ["A. 120", "B. 147", "C. 170", "D. 200"]
    correct_options = ["A. 143", "B. 147", "C. 170", "D. 200"]

    assert _exercise_validation_error(question, wrong_options, "B", source)
    assert _exercise_validation_error(question, correct_options, "A", source) == ""


def test_exercice_rejette_une_question_de_restitution():
    question = "Quel est le chiffrement utilisé pour chaque bloc du message ?"
    options = [
        "A. Chiffrement par addition",
        "B. Chiffrement par multiplication",
        "C. Exponentiation modulo n",
        "D. Chiffrement par soustraction",
    ]

    assert _exercise_validation_error(question, options, "C", "Le RSA chiffre chaque bloc.") == (
        "question de cours au lieu d'un exercice d'application"
    )


def test_exercice_rejette_les_valeurs_numeriques_absentes_du_support():
    question = "Calculez 5 fois 7."

    assert _exercise_validation_error(
        question,
        ["A. 35", "B. 12", "C. 2", "D. 57"],
        "A",
        "Le produit de deux nombres p et q donne n.",
    ) == "donnée numérique absente du support"


def test_exercice_valide_le_nombre_de_coprimes():
    question = "Quel est le nombre d'entiers entre 1 et 30 qui sont premiers avec 30 ?"

    options = ["A. 8", "B. 6", "C. 4", "D. 2"]
    source = "L'indicatrice d'Euler compte les entiers entre 1 et n premiers avec n=30."
    assert _exercise_validation_error(question, options, "A", source) == ""
    assert _exercise_validation_error(question, options, "B", source)


def test_exercice_verifie_l_inverse_modulaire_rsa():
    question = "Quelle est la valeur de e pour le RSA avec n=143 et d=113 ?"
    source = "On choisit p=11 et q=13. On a n=143, phi(n)=120 et e=17, d=113."
    wrong_options = ["A. 2", "B. 3", "C. 5", "D. 7"]
    correct_options = ["A. 2", "B. 3", "C. 5", "D. 17"]

    assert _exercise_validation_error(question, wrong_options, "D", source)
    assert _exercise_validation_error(question, correct_options, "D", source) == ""


ECHANTILLON = [
    ("Calculez la vitesse : 84 / 7 = 12 m/s.", "calcul"),
    ("Résolvez 3x² - 5x - 7 = 0.", "calcul"),
    ("Un train parcourt 120 km en 2 h. Calculez 120 / 2.", "calcul"),
    ("Définissez la vitesse moyenne.", "théorique"),
    ("Un algorithme est une suite finie d'instructions.", "théorique"),
    ("La dérivée mesure la variation d'une fonction.", "théorique"),
]
CAS_PIEGE = ("Le web a été inventé en 1989 par Tim Berners-Lee.", "théorique")


def test_cas_b_concordance_heuristique_vs_verite_terrain():
    from shared.document.detection import detection_section_heuristic

    def predit(texte):
        s = Section(id="x", title="x", level=None, text=texte, summary="",
                    notion_ids=None, pages=[])
        return detection_section_heuristic(s).content_type

    ok = sum(predit(t) == attendu for t, attendu in ECHANTILLON)
    acc = ok / len(ECHANTILLON)
    print(f"\n[US-38] Cas B : concordance {ok}/{len(ECHANTILLON)} = {acc:.0%}")
    t, attendu = CAS_PIEGE
    print(f"[US-38] Cas B (piège date + trait d'union) : prédit={predit(t)!r}, attendu={attendu!r}")
    assert acc >= 0.8