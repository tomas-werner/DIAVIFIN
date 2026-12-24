"""Server-owned pilot assignment. Never turn a pilot UUID into a SQL user ID."""

import json
from datetime import datetime, timezone
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

FORM = "workflow.task"
STATUSES = ("open", "in_progress", "done", "cancelled")


def operational_status(values):
    value = values.get("status")
    if value is None or value == "":
        return "open"
    if not isinstance(value, str) or value not in STATUSES:
        raise ValueError("État opérationnel de tâche invalide.")
    return value


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: StrictInt = Field(ge=0)
    task_id: str = Field(min_length=1, max_length=128)
    year_id: str = Field(min_length=1, max_length=128)
    action: Literal["assign", "start", "finish", "cancel"]
    assignee: str | None = Field(default=None, min_length=1, max_length=36)


def guard(before, after, authorized):
    for rid, (code, row) in after.items():
        if code != FORM:
            continue
        old = before.get(rid, (None, {}))[1]
        if old == row:
            continue
        if not row.get("deleted"):
            try:
                operational_status(row["values"])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        for key in ("assigned_to", "source_document_id"):
            old_value, new_value = (
                old.get("values", {}).get(key),
                row["values"].get(key),
            )
            if new_value != old_value and not (
                old_value in ("", None) and new_value in ("", None)
            ):
                raise HTTPException(422, "Référence serveur réservée.")
        if rid != authorized:
            if row.get("pilot_assignee") != old.get("pilot_assignee"):
                raise HTTPException(403, "Affectation réservée au service des tâches.")
            if old.get("pilot_assignee") and (
                row["values"] != old["values"] or row.get("deleted")
            ):
                raise HTTPException(
                    409, "Tâche affectée. Utiliser le circuit des tâches."
                )


def scope(records, task, company, year):
    def checked(rid, form, fiscal):
        pair = records.get(rid) if isinstance(rid, str) else None
        if (
            not pair
            or pair[0] != form
            or pair[1].get("deleted")
            or pair[1].get("company") != company
        ):
            raise HTTPException(422, "Référence hors dossier ou inactive.")
        if fiscal and pair[1].get("year") != year:
            raise HTTPException(422, "Référence hors exercice.")
        return pair[1]["values"]

    if not company or task.get("company") != company or task.get("year") != year:
        raise HTTPException(422, "Tâche hors société ou exercice.")
    if checked(year, "core.fiscal_year", False).get("closed") not in (
        False,
        None,
        "false",
        "0",
    ):
        raise HTTPException(409, "Exercice fermé.")
    for key, form in [("period_id", "core.period"), ("mission_id", "workflow.mission")]:
        ref = task["values"].get(key)
        if ref not in (None, ""):
            item = checked(ref, form, True)
            if item.get("fiscal_year_id", year) != year:
                raise HTTPException(422, "Exercice incohérent.")


def execute(conn, wid, user, body):
    from . import collaboration as c, team_work as team

    sp, role = c.lock_workspace(conn, wid, user)
    if role not in ("reviewer", "editor"):
        raise HTTPException(403, "Lecture seule.")
    if sp["revision"] != body.revision:
        raise HTTPException(409, "Dossier modifié. Actualiser.")
    state = json.loads(sp["state"])
    records = c.record_map(state)
    code, row = records.get(body.task_id, (None, None))
    if code != FORM or row.get("deleted"):
        raise HTTPException(404, "Tâche introuvable.")
    scope(records, row, sp["company_id"], body.year_id)
    values = row["values"]
    try:
        status = operational_status(values)
    except ValueError as exc:
        raise HTTPException(409, "État historique de tâche à vérifier.") from exc
    if (
        row["status"] != "draft"
        or status not in ("open", "in_progress")
        or values.get("assigned_to") not in (None, "")
        or values.get("source_document_id") not in (None, "")
    ):
        raise HTTPException(409, "Tâche verrouillée ou liaison historique à vérifier.")
    team.require_right(
        conn, wid, user["id"], "delete" if body.action == "cancel" else "edit"
    )
    if (body.action == "assign") != (body.assignee is not None):
        raise HTTPException(422, "Responsable incompatible avec l’action.")
    if body.action in ("assign", "cancel"):
        if role != "reviewer":
            raise HTTPException(403, "Contrôleur requis.")
        if body.action == "assign":
            team.require_assignee(conn, wid, body.assignee)
            if row.get("pilot_assignee") == body.assignee:
                raise HTTPException(409, "Responsable déjà affecté.")
            row["pilot_assignee"] = body.assignee
            values["status"] = "open"
        else:
            values["status"] = "cancelled"
    else:
        if user["id"] != row.get("pilot_assignee") or not team.eligible(
            conn, wid, user["id"]
        ):
            raise HTTPException(403, "Responsable habilité requis.")
        expected, target = {
            "start": ("open", "in_progress"),
            "finish": ("in_progress", "done"),
        }[body.action]
        if status != expected:
            raise HTTPException(409, "Transition impossible.")
        values["status"] = target
    if type(row.get("version", 1)) is not int:
        raise HTTPException(422, "Version invalide.")
    row["version"] = row.get("version", 1) + 1
    row["updated"] = datetime.now(timezone.utc).isoformat()
    result = c.commit_workspace(conn, sp, role, user, state, server_task_id=row["id"])
    return dict(revision=result["revision"], status=values["status"], task_id=row["id"])


def pending(space):
    state = json.loads(space["state"])
    years = {
        r["id"]: r["values"].get("label")
        for r in state["rows"].get("core.fiscal_year", [])
    }
    tasks = []
    for r in state["rows"].get(FORM, []):
        if r.get("deleted") or r["status"] != "draft":
            continue
        try:
            status = operational_status(r["values"])
        except ValueError:
            # Leave historical invalid values intact; do not offer them as open tasks.
            continue
        if status in ("open", "in_progress"):
            tasks.append(dict(
                id=r["id"],
                title=str(r["values"].get("label") or r["id"]),
                year_id=r.get("year"),
                year=years.get(r.get("year")),
                owner=r.get("pilot_assignee"),
                status=status,
            ))
    return tasks
