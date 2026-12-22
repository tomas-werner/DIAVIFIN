"""Reconcile a staged candidate with Alpha without rewriting the Alpha reference."""

from pathlib import Path
import json
from tools.patrimoine_v5 import ROOT, baseline, digest

ALPHA = "d2fc87e1152514083bbd4e2602528575322ae2055fb28015c171313253df8083"
DELTA = "docs/patrimoine/V51_delta.json"


def verify(root=ROOT, *, private=False):
    from tools.package_release import REGISTRY_PATH, REGISTRY_SHA256

    state = baseline(root)
    if state["baseline_manifest_sha256"] != ALPHA or state["baseline_files"] != 1306:
        raise ValueError("Alpha manifest mismatch")
    delta = json.loads((root / DELTA).read_text(encoding="utf-8"))
    if (
        sorted(delta["consolidated"]) != sorted(state["missing"])
        or any(not name.endswith(".md") for name in state["missing"])
        or set(delta["revised"]) != set(state["changed"])
    ):
        raise ValueError("Undeclared Alpha difference")
    for name in state["changed"]:
        target = root / name
        if (
            not target.is_file()
            or target.is_symlink()
            or digest(target) != delta["revised"][name]
        ):
            raise ValueError("Candidate mismatch: " + name)
    if private:
        register = root / REGISTRY_PATH
        if register.is_symlink() or digest(register) != REGISTRY_SHA256:
            raise ValueError("Historical register mismatch")
    return dict(
        unchanged=state["unchanged_count"],
        revised=len(state["changed"]),
        consolidated=len(state["missing"]),
        historical_register_verified=private,
        production_authorized=False,
    )


if __name__ == "__main__":
    print(json.dumps(verify()))
