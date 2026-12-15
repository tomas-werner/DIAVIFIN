"""Browser acceptance through the real loopback Docker TLS proxy.

CI-only synthetic fixture. No TLS bypass, public host, real accounts or
screenshots/trace artifacts containing session tokens or MFA credentials.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.mfa import code_at
from backend.release import RELEASE
from playwright.sync_api import sync_playwright, expect

ORIGIN = "https://localhost:8443"


def read_fixture(path):
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Only the ephemeral GitHub Actions fixture is supported")
    root = Path(os.environ["RUNNER_TEMP"]).resolve()
    path = path.resolve()
    if root not in path.parents or path.stat().st_mode & 0o077:
        raise ValueError("Private temporary fixture required")
    fixture = json.loads(path.read_text(encoding="utf-8"))
    if set(fixture) != {"workspaces", "otp_secret"} or len(fixture["workspaces"]) != 2:
        raise ValueError("Invalid fixture")
    return fixture


def trust_ci_certificate(home, cert):
    # Chromium versions use one of these per-user NSS databases.
    # Trust is restricted to this temporary profile; no OS trust modification.
    for rel in (".pki/nssdb", ".local/share/pki/nssdb"):
        db = home / rel
        db.mkdir(parents=True, mode=0o700)
        def run(*args):
            subprocess.run(["certutil", *args, "-d", "sql:" + str(db)],
                           check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=20)
        run("-N", "--empty-password")
        run("-A", "-n", "DIAVIFIN ephemeral localhost CI", "-t", "C,,",
            "-i", str(cert))


def browser_api(page, path):
    # Execute through Chromium's real origin and trust store, not Playwright's
    # Node APIRequestContext, which has a separate certificate trust store.
    if not path.startswith("/api/") or path.startswith("//"):
        raise ValueError("Same-origin API path required")
    return page.evaluate("""async path => {
        const response = await fetch(path, {credentials: 'same-origin', cache: 'no-store'});
        return {status: response.status, body: await response.json()};
    }""", path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--ca", required=True, type=Path)
    args = parser.parse_args()
    fixture = read_fixture(args.fixture)
    allowed, denied = fixture["workspaces"]
    secret = bytes.fromhex(fixture["otp_secret"])
    if len(secret) != 20:
        raise ValueError("Invalid synthetic OTP")
    errors = []
    with tempfile.TemporaryDirectory(prefix="diavifin-nss-") as tmp, sync_playwright() as p:
        home = Path(tmp)
        trust_ci_certificate(home, args.ca.resolve())
        browser = p.chromium.launch(headless=True, env={**os.environ, "HOME": str(home),
                "XDG_DATA_HOME": str(home / ".local/share")})
        try:
            ctx = browser.new_context(ignore_https_errors=False, viewport={"width":1440,"height":900})
            page = ctx.new_page()
            page.set_default_timeout(20000)
            # Do not log JS error contents: record presence only.
            page.on("pageerror", lambda _: errors.append("pageerror"))
            response = page.goto(ORIGIN + "/collaboration", wait_until="domcontentloaded")
            assert response and response.status == 200
            assert page.evaluate("window.isSecureContext") is True
            assert browser_api(page, "/api/health")["body"]["release"] == RELEASE
            assert browser_api(page, "/api/collab/workspaces")["status"] == 401
            expect(page.locator("#loginForm")).to_be_visible()
            page.locator("#loginName").fill("editor-a")
            page.locator("#loginPassword").fill("Synthetic-cloud6-only!")
            with page.expect_response(lambda r: r.url.endswith("/api/collab/login") and
                                      r.request.method == "POST") as failure:
                page.locator("#loginForm button").click()
            assert failure.value.status == 401, "MFA was not enforced"
            expect(page.locator("#loginForm button")).to_be_enabled()
            page.locator("#loginOtp").fill(code_at(secret, int(time.time()) // 30))
            with page.expect_response(lambda r: r.url.endswith("/api/collab/login") and
                                      r.request.method == "POST") as success:
                page.locator("#loginForm button").click()
            assert success.value.status == 200, "MFA login failed"
            expect(page.locator("#dashboard")).to_be_visible()
            expect(page.locator("#spaces article")).to_have_count(1)
            expect(page.locator("#spaces")).to_contain_text("Synthetic editor-a")
            expect(page.locator("#admin")).to_be_hidden()
            assert browser_api(page, "/api/collab/workspaces/" + denied)["status"] in (403,404)
            assert browser_api(page, "/api/ops/status")["status"] == 403
            cookies = ctx.cookies(ORIGIN)
            assert any(c["secure"] and c["httpOnly"] and c["sameSite"] == "Strict"
                       for c in cookies), "Secure session cookie missing"
            expect(page.locator('#spaces a[href="/workspace/' + allowed + '"]')).to_be_visible()
            page.locator('#spaces a[href="/workspace/' + allowed + '"]').click()
            expect(page.locator("#sharedbar")).to_be_visible()
            expect(page.locator("#sharedbar")).to_contain_text("Synthetic editor-a")
            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#sharedbar")).to_be_visible()
            page.goto(ORIGIN + "/collaboration", wait_until="domcontentloaded")
            expect(page.locator("#spaces article")).to_have_count(1)
            page.set_viewport_size({"width":390,"height":844})
            expect(page.locator("#logout")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            with page.expect_response(lambda r: r.url.endswith("/api/collab/logout") and
                                      r.request.method == "POST") as logout:
                page.locator("#logout").click()
            assert logout.value.status == 200
            expect(page.locator("#loginForm")).to_be_visible()
            assert browser_api(page, "/api/collab/me")["status"] == 401
            assert not errors, "Browser JavaScript errors observed"
            ctx.close()
        finally:
            browser.close()
    print("PASS hosted HTTPS browser: certificate trust, MFA, workspace, session isolation, reload, mobile portal and logout; synthetic only; NO-GO production")


if __name__ == "__main__":
    main()
