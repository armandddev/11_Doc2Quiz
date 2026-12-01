from datetime import datetime, timezone

from Doc2Quiz.db import get_db


async def get_context_summary(user_id: str) -> str | None:
    """Retourne le résumé courant d'un profil."""
    document = await get_db().context_summaries.find_one(
        {"user_id": user_id},
        {"résumé": 1},
    )
    summary = document.get("résumé") if document else None
    return summary.strip() if isinstance(summary, str) and summary.strip() else None


async def get_context_summary_details(user_id: str) -> dict | None:
    """
    Retourne le contexte complet d'un profil pour l'affichage :
    {"resume": str, "date_maj": datetime | None, "nb_retours_utilises": int}.
    Retourne None si aucun résumé n'existe (ou s'il est vide).
    """
    document = await get_db().context_summaries.find_one(
        {"user_id": user_id},
        {"résumé": 1, "date_maj": 1, "nb_retours_utilisés": 1},
    )
    if not document:
        return None

    summary = document.get("résumé")
    if not isinstance(summary, str) or not summary.strip():
        return None

    return {
        "resume": summary.strip(),
        "date_maj": document.get("date_maj"),
        "nb_retours_utilises": int(document.get("nb_retours_utilisés") or 0),
    }


async def save_context_summary(
    user_id: str,
    summary: str,
    feedback_count: int,
) -> None:
    """Crée ou remplace le résumé d'un profil."""
    await get_db().context_summaries.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "user_id": user_id,
                "résumé": summary,
                "date_maj": datetime.now(timezone.utc),
                "nb_retours_utilisés": feedback_count,
            }
        },
        upsert=True,
    )


async def delete_context_summary(user_id: str) -> None:
    await get_db().context_summaries.delete_one({"user_id": user_id})
