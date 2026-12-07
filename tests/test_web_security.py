"""The local editor only accepts its own page: Host, Origin and per-run token checks."""
from fastapi.testclient import TestClient

from wristmodes.web import app as web

BASE = f"http://127.0.0.1:{web.PORT}"


def client(base=BASE):
    return TestClient(web.app, base_url=base)


def test_wrong_host_refused():
    # DNS rebinding: an attacker's name pointing at 127.0.0.1 arrives with its own Host.
    assert client("http://evil.example:%d" % web.PORT).get("/api/modes").status_code == 403


def test_page_carries_token_and_reads_work():
    c = client()
    page = c.get("/")
    assert page.status_code == 200 and web.TOKEN in page.text
    assert c.get("/api/ping").json() == {"app": "wristmodes"}


def test_changes_need_token():
    c = client()
    body = {"key": "not-a-key", "name": "x"}
    assert c.post("/api/labels", json=body).status_code == 403
    h = {web.TOKEN_HEADER: web.TOKEN}
    assert c.post("/api/labels", json=body, headers={**h, "Origin": "http://evil.example"}).status_code == 403
    # Right token, own origin: reaches the handler (which rejects the bad key with 400).
    assert c.post("/api/labels", json=body, headers={**h, "Origin": BASE}).status_code == 400
    assert c.post("/api/labels", json=body, headers=h).status_code == 400


def test_localhost_name_allowed():
    assert client(f"http://localhost:{web.PORT}").get("/api/ping").status_code == 200
