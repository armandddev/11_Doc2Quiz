import csv
import json
import pytest
from Doc2Quiz.service.prompts import build_section_context
from Doc2Quiz.service.comparison.blind_export import export_blind_sheets

SECTION = {"title": "Thermodynamique", "content": "Premier principe : ΔU = Q + W."}


def test_full_contains_content():
    assert "ΔU = Q + W" in build_section_context(SECTION, "full")


def test_topic_only_hides_content():
    ctx = build_section_context(SECTION, "topic_only")
    assert "Thermodynamique" in ctx and "ΔU" not in ctx


def test_unknown_mode_raises():
    with pytest.raises(ValueError):
        build_section_context(SECTION, "autre")


def test_default_mode_is_full():
    from Doc2Quiz.config import settings
    assert settings.prompt_mode == "full"


def test_blind_export_hides_mode(tmp_path):
    q = {"question": "Q ?", "options": ["A. a", "B. b", "C. c", "D. d"],
         "correct": "A", "section": {"title": "T"}}
    results = [{"doc_id": "d1", "subject": "S", "case": "courte", "mode": m,
                "questions": [q]} for m in ("full", "topic_only")]
    export_blind_sheets(results, out_dir=str(tmp_path))

    text = (tmp_path / "a_noter_aveugle.csv").read_text(encoding="utf-8")
    assert "topic_only" not in text and "full" not in text

    key = json.loads((tmp_path / "cle_secrete.json").read_text())
    ids = [r["question_id"] for r in csv.DictReader(open(tmp_path / "a_noter_aveugle.csv", encoding="utf-8"))]
    assert set(ids) == set(key)