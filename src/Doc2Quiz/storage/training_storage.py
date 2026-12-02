"""Résultats d'entraînement : un document par tentative terminée."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.errors import InvalidId

from db import get_db

PARIS = ZoneInfo("Europe/Paris")
TRAINING_HEADERS = ["Date", "Support", "Score", "Réussite"]
MAX_RESULTS = 50


async def get_generation_info(generation_id: str, user_id: str) -> dict | None:
    """Infos d'un QCM, ou None s'il n'existe pas ou n'appartient pas à user_id."""
    try:
        oid = ObjectId(generation_id)
    except (InvalidId, TypeError):
        return None
    return await get_db().generations.find_one(
        {"_id": oid, "user_id": user_id},
        {"document_name": 1, "level": 1, "revision": 1},
    )


async def save_training_result(
    user_id: str, generation_id: str, score: int, total: int
) -> bool:
    """Enregistre une tentative. Retourne False si le QCM n'est pas à l'utilisateur."""
    generation = await get_generation_info(generation_id, user_id)
    if generation is None:
        return False
    await get_db().training_results.insert_one(
        {
            "user_id": user_id,
            "generation_id": generation_id,
            "document_name": generation.get("document_name", ""),
            "score": score,
            "total": total,
            "created_at": datetime.now(timezone.utc),
        }
    )
    return True


async def get_training_results_for_user(user_id: str) -> list[dict]:
    """Tentatives de l'utilisateur, de la plus récente à la plus ancienne."""
    cursor = get_db().training_results.find({"user_id": user_id}).sort("created_at", -1)
    results = []
    async for result in cursor:
        results.append(result)
        if len(results) >= MAX_RESULTS:
            break
    return results


def format_training_rows(results: list[dict]) -> tuple[list[list], list[str]]:
    """Retourne les lignes du tableau et l'id du QCM de chaque ligne."""
    rows, ids = [], []
    for result in results:
        date = result.get("created_at")
        if date is not None:
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            date = date.astimezone(PARIS).strftime("%d/%m/%Y %H:%M")
        score, total = result.get("score", 0), result.get("total", 0)
        rows.append([
            date or "",
            result.get("document_name") or "—",
            f"{score}/{total}" if total else "Non noté",
            f"{round(100 * score / total)} %" if total else "—",
        ])
        ids.append(result.get("generation_id", ""))
    return rows, ids
