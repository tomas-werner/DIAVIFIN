"""Server policy on a project horizon. No implicit expense authorization."""

import os
import re
from decimal import Decimal
from fastapi import HTTPException


def evaluate(src, remaining, *, confirmed=True):
    mode = os.getenv("DIAVIFIN_BUDGET_LIMIT_MODE", "warn")
    threshold = os.getenv("DIAVIFIN_BUDGET_WARNING_PERCENT", "100")
    if mode not in ("warn", "block") or not re.fullmatch(r"[1-9][0-9]?|100", threshold):
        raise HTTPException(503, "Configuration du seuil budgétaire invalide.")
    result = dict(
        mode=mode,
        warning_percent=int(threshold),
        blocked=False,
        status="incomplete",
        message="Couverture incomplète. Vérifier le budget et le réalisé.",
    )
    if (
        not confirmed
        or src.get("budget_missing_grains")
        or src["budget_entered"] is None
        or src["actual_entered"] is None
        or remaining is None
    ):
        result["blocked"] = mode == "block"
        return result
    budget = Decimal(src["budget_entered"])
    total = Decimal(src["actual_entered"]) + Decimal(remaining)
    if budget < 0:
        result.update(
            blocked=mode == "block", message="Budget de charges négatif à vérifier."
        )
        return result
    result.update(excess=str(max(Decimal(0), total - budget)), projected=str(total))
    if total > budget:
        result.update(
            status="over",
            blocked=mode == "block",
            message="Dépassement du budget. "
            + ("Enregistrement bloqué." if mode == "block" else "Alerte."),
        )
    elif total > 0 and total * 100 >= budget * int(threshold):
        result.update(
            status="warning", message=f"Seuil de vigilance de {threshold} % atteint."
        )
    else:
        result.update(status="within", message="Sous le seuil de vigilance.")
    return result


def enforce(src, remaining):
    decision = evaluate(src, remaining)
    if decision["blocked"]:
        raise HTTPException(409, decision["message"])
    return decision
