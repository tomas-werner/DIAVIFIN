"""Concurrent workflow assignment in two independent pilot workspaces."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup, H, row
from backend import collaboration as c
from sqlalchemy import update


def main():
    with tempfile.TemporaryDirectory() as td:
        _, ids, clients, wid, url, adm, state = setup(td)
        admin, editor, other, viewer, outside = [
            clients[k] for k in ("admin", "editor", "other", "viewer", "outside")
        ]
        state["rows"]["workflow.task"] = [
            row(
                "task",
                dict(label="Clôture", status="open", period_id="period"),
                "co",
                "fy",
            )
        ]

        def save(rev, s):
            return admin.put(url, headers=H, json=dict(revision=rev, state=s))

        task = state["rows"]["workflow.task"][0]
        # Operational status must agree with the catalog even via generic save.
        for invalid in ("unknown", False, 0, [], {}):
            task["values"]["status"] = invalid
            assert save(1, state).status_code == 422, invalid
        # A missing status is the historical default, open.
        del task["values"]["status"]
        task["values"]["assigned_to"] = ids["editor"]
        assert save(1, state).status_code == 422
        del task["values"]["assigned_to"]
        save(1, state).raise_for_status()
        assert admin.get(url + "/team").json()["workflow_tasks"][0]["status"] == "open"

        def act(client, revision=2, action="assign", **kw):
            body = dict(revision=revision, task_id="task", year_id="fy", action=action)
            if action == "assign":
                body["assignee"] = ids["editor"]
            return client.post(url + "/team/workflow", headers=H, json={**body, **kw})

        assert act(outside).status_code == 404
        assert act(editor).status_code == act(viewer).status_code == 403
        assert act(admin, year_id="foreign").status_code == 422
        different = admin.post(
            "/api/collab/admin/workspaces", headers=H, json={"label": "Autre société"}
        ).json()["id"]
        admin.put(
            "/api/collab/admin/workspaces/" + different + "/members",
            headers=H,
            json=dict(user_id=ids["outside"], role="editor"),
        ).raise_for_status()
        assert act(admin, assignee=ids["outside"]).status_code == 422
        assert act(admin, assignee=ids["viewer"]).status_code == 422
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _: act(admin).status_code, range(2)))
        assert sorted(outcomes) == [200, 409], outcomes
        assert act(admin, 3).status_code == 409
        assert act(other, 3, "start").status_code == 403
        assert act(editor, 3, "finish").status_code == 409
        forged = admin.get(url).json()["state"]
        forged["rows"]["workflow.task"][0]["pilot_assignee"] = ids["other"]
        assert save(3, forged).status_code == 403
        act(editor, 3, "start").raise_for_status()
        admin.put(
            adm + "/members", headers=H, json=dict(user_id=ids["editor"], role="viewer")
        ).raise_for_status()
        assert act(editor, 4, "finish").status_code == 403
        with c.engine().begin() as conn:
            conn.execute(
                update(c.users)
                .where(c.users.c.id == ids["editor"])
                .values(active=False)
            )
        assert act(admin, 4).status_code == 422
        act(admin, 4, assignee=ids["other"]).raise_for_status()
        act(other, 5, "start").raise_for_status()
        act(other, 6, "finish").raise_for_status()
        assert act(admin, 7).status_code == 409
        assert not admin.get(url + "/team").json()["workflow_tasks"]
        final = admin.get(url).json()["state"]["rows"]["workflow.task"][0]
        assert final["status"] == "draft" and final["values"]["status"] == "done"
        print(
            "PASS workflow.task assignment, concurrent conflict, isolation, revocation and transitions"
        )


if __name__ == "__main__":
    main()
