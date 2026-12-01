from typing import Literal

PromptMode = Literal["full", "topic_only"]
MODES: tuple[str, ...] = ("full", "topic_only")


def _get(section: dict, *keys: str, default: str = "") -> str:
    for k in keys:
        if section.get(k):
            return str(section[k])
    return default


def build_section_context(section: dict, prompt_mode: str = "full") -> str:
    """Bloc de contexte injecté dans le prompt. Seule partie qui dépend du mode."""
    title = _get(section, "title", "titre", "name", default="Section")
    if prompt_mode == "full":
        content = _get(section, "content", "text", "contenu")
        return f"Section : {title}\n\nContenu du cours :\n{content}"
    if prompt_mode == "topic_only":
        return (
            f"Thématique : {title}\n\n"
            "Le contenu du cours n'est pas fourni. "
            "Base-toi sur tes connaissances générales de cette thématique."
        )
    raise ValueError(f"prompt_mode inconnu : {prompt_mode}")