"""Synthetic SQLite or isolated PostgreSQL HTTP concurrency; not production capacity or SLO."""

import argparse, concurrent.futures, copy, json, math, statistics, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.server import app
from backend import collaboration as c
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.test_records import row
from tests.recipe_storage_v51 import isolated_pilot
from backend.migrate_records import verify_all

H = {"X-DIAVIFIN-Request": "workspace"}
N = 8
LINES = 500
ROUNDS = 2
BASE = "/api/collab"


def latency(values):
    return {
        "median_ms": round(statistics.median(values), 1),
        "p95_ms": round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 1),
        "max_ms": round(max(values), 1),
    }


def main(postgres=False):
    with isolated_pilot("v51-load", postgres) as backend:
        c.create_account("rc303-admin", "Synthetic admin", "Synthetic-test-1!", True)

        def login(n, p):
            t = TestClient(app)
            t.post(BASE + "/login", headers=H, json={"login": n, "password": p}).raise_for_status()
            return t

        a = login("rc303-admin", "Synthetic-test-1!")
        wid = a.post(BASE + "/admin/workspaces", headers=H, json={"label": "Synthetic load RC30.3"}).json()[
            "id"
        ]
        url = BASE + "/workspaces/" + wid
        clients = []
        editors = []
        for i in range(N):
            name = f"rc303-user-{i}"
            pw = f"Synthetic-test-{i + 10}!"
            uid = c.create_account(name, f"Editor {i}", pw)
            a.put(
                BASE + "/admin/workspaces/" + wid + "/members",
                headers=H,
                json={"user_id": uid, "role": "editor"},
            ).raise_for_status()
            clients.append(login(name, pw))
            editors.append(uid)
        s = c.empty_state()
        s["rows"] = {
            "core.company": [row("co", dict(code="LOAD", legal_name="Synthetic"))],
            "core.establishment": [
                row(f"e{i}", dict(code=f"E{i}", name=f"Synthetic {i}"), "co") for i in range(LINES)
            ],
        }
        a.put(url, headers=H, json={"revision": 0, "state": s}).raise_for_status()
        lat = []
        started = time.perf_counter()

        def roundtrip(ids, tag):
            base = a.get(url).json()
            rows = {r["id"]: r for r in base["state"]["rows"]["core.establishment"]}
            bar = threading.Barrier(N)

            def write(i):
                rid = ids[i]
                r = copy.deepcopy(rows[rid])
                r["values"]["name"] = f"{tag}-{i}"
                r["version"] += 1
                body = {
                    "base_revision": base["revision"],
                    "changes": [
                        {
                            "form_code": "core.establishment",
                            "record": r,
                            "expected_revision": base["row_revisions"][rid],
                        }
                    ],
                }
                bar.wait(timeout=15)
                t = time.perf_counter()
                resp = clients[i].patch(url + "/records", headers=H, json=body)
                return i, resp.status_code, (time.perf_counter() - t) * 1000

            with concurrent.futures.ThreadPoolExecutor(max_workers=N) as pool:
                return list(pool.map(write, range(N)))

        expected = {}
        actors = {}
        for rd in range(ROUNDS):
            ids = [f"e{rd * N + i}" for i in range(N)]
            out = roundtrip(ids, f"round{rd}")
            assert all(code == 200 for _, code, _ in out), out
            lat.extend(t for _, _, t in out)
            expected.update({rid: f"round{rd}-{i}" for i, rid in enumerate(ids)})
            actors.update(zip(ids, editors))
        collision = roundtrip(["e499"] * N, "collision")
        assert sorted(code for _, code, _ in collision) == [200] + [409] * (N - 1), collision
        winner = next(i for i, code, _ in collision if code == 200)
        expected["e499"] = f"collision-{winner}"
        actors["e499"] = editors[winner]

        def read(i):
            t = time.perf_counter()
            r = clients[i].get(url + "/records?form_code=core.establishment&limit=50")
            r.raise_for_status()
            assert r.json()["total"] == LINES and len(r.json()["records"]) == 50
            return (time.perf_counter() - t) * 1000

        with concurrent.futures.ThreadPoolExecutor(max_workers=N) as pool:
            reads = list(pool.map(read, range(N)))
        # Replay a stale report across all sessions, then request the same
        # verified snapshot concurrently. Readers cannot change the head.
        snapshot = a.get(url).json()
        ready = threading.Barrier(N)

        def review(i):
            endpoint = url + "/form-center/review"
            failed = clients[i].post(endpoint, headers=H, json={"expected_revision": 1})
            assert failed.status_code == 409
            ready.wait(timeout=20)
            start = time.perf_counter()
            response = clients[i].post(endpoint, headers=H, json={"expected_revision": snapshot["revision"]})
            response.raise_for_status()
            result = response.json()
            assert result["revision"] == snapshot["revision"] and len(result["forms"]) == 115
            assert sum(f["active"] for f in result["forms"]) == LINES + 1
            return (time.perf_counter() - start) * 1000, result["source_digest"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=N) as pool:
            reviews = list(pool.map(review, range(N)))
        assert len({digest for _, digest in reviews}) == 1
        final = a.get(url).json()
        assert final == snapshot
        actual = {r["id"]: r["values"]["name"] for r in final["state"]["rows"]["core.establishment"]}
        assert (
            len(actual) == LINES
            and all(actual[k] == v for k, v in expected.items())
            and final["revision"] == 1 + N * ROUNDS + 1
        )
        assert actual == {f"e{i}": expected.get(f"e{i}", f"Synthetic {i}") for i in range(LINES)}
        assert verify_all()["records"] == LINES + 1
        with c.engine().connect() as db:
            # Match every successful request to its audit event and committed row.
            events = c.record_events
            updates = (
                db.execute(
                    select(events)
                    .where(events.c.workspace_id == wid, events.c.revision > 1)
                    .order_by(events.c.revision)
                )
                .mappings()
                .all()
            )
            assert [x["revision"] for x in updates] == list(range(2, final["revision"] + 1))
            assert {x["record_id"]: x["actor_id"] for x in updates} == actors
            for event in updates:
                rid = event["record_id"]
                assert event["action"] == "update" and event["revision"] == final["row_revisions"][rid]
                assert json.loads(event["payload"])["values"]["name"] == expected[rid]
            if postgres:
                # PostgreSQL may prefer scanning this small, low-selectivity sample.
                plan = db.exec_driver_sql(
                    "EXPLAIN (FORMAT JSON) SELECT record_id FROM pilot_records WHERE workspace_id=%s "
                    "AND form_code=%s AND fiscal_year_id IS NULL AND deleted=false AND status=%s",
                    (wid, "core.establishment", "draft"),
                ).scalar_one()
                index_used = "ix_pilot_records_scope" in json.dumps(plan)
            else:
                plan = db.exec_driver_sql(
                    "EXPLAIN QUERY PLAN SELECT record_id FROM pilot_records WHERE workspace_id=? AND form_code=? AND fiscal_year_id IS NULL AND deleted=0 AND status=?",
                    (wid, "core.establishment", "draft"),
                ).fetchall()
                index_used = any("ix_pilot_records_scope" in str(x) for x in plan)
                assert index_used, plan
        result = {
            "backend": backend,
            "concurrent_editors": N,
            "synthetic_records": LINES + 1,
            "disjoint_writes": len(lat),
            "collision_successes": sum(code == 200 for _, code, _ in collision),
            "collision_rejections": sum(code == 409 for _, code, _ in collision),
            "lost_updates": 0,
            "verified_update_events": len(updates),
            "final_revision": final["revision"],
            "scope_index_used_for_sample_query": index_used,
            "write_latency": latency(lat),
            "collision_latency": latency([t for _, _, t in collision]),
            "paginated_read_latency": latency(reads),
            "register_review_latency": latency([t for t, _ in reviews]),
            "stale_reviews_rejected": len(reviews),
            "elapsed_s": round(time.perf_counter() - started, 2),
            "production_authorized": False,
            "scope": backend + "; in-process HTTP API; synthetic, no TLS network or actual business load",
        }
        print("PASS RC30.3 benchmark " + json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--postgres", action="store_true")
    main(parser.parse_args().postgres)
