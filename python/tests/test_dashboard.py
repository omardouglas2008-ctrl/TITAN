"""Dashboard server: who may read it, what it can write, and that nothing in it can trade."""
import http.client
import json
from types import SimpleNamespace

import pytest

from titan.dashboard.server import PAGE, start_server
from titan.monitor import pending_stop


@pytest.fixture
def site(tmp_path):
    server, url = start_server(SimpleNamespace(snapshot={"hello": 1}, titan_dir=tmp_path), port=0, key="right")
    port = server.server_address[1]

    def call(method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        out = SimpleNamespace(status=r.status, body=r.read().decode(), headers=r.headers)
        c.close()
        return out
    call.origin, call.dir, call.url, call.address = f"http://127.0.0.1:{port}", tmp_path, url, server.server_address
    yield call
    server.shutdown()
    server.server_close()


def test_listens_on_this_computer_only(site):
    assert site.address[0] == "127.0.0.1"


def test_page_and_status_need_the_key(site):
    assert site("GET", "/?key=right").status == 200
    for path in ("/", "/?key=wrong", "/?key="):
        assert site("GET", path).status == 403
    assert json.loads(site("GET", "/api/status", X_Titan_Key="right").body) == {"hello": 1}
    assert site("GET", "/api/status").status == site("GET", "/api/status?key=right").status == 403


def test_another_host_name_is_refused(site):
    assert site("GET", "/?key=right", Host="evil.example").status == 403
    assert site("GET", "/api/status", Host="evil.example:80", X_Titan_Key="right").status == 403


def test_page_only_runs_its_own_script(site):
    r = site("GET", "/?key=right")
    csp = r.headers["Content-Security-Policy"]
    nonce = csp.split("script-src 'nonce-")[1].split("'")[0]
    assert "default-src 'none'" in csp and "unsafe" not in csp and "frame-ancestors 'none'" in csp
    assert r.body.count(f'nonce="{nonce}"') == 2 and "{{nonce}}" not in r.body
    assert "innerHTML" not in r.body and "https://" not in r.body


def test_stop_request(site):
    ok = dict(X_Titan_Key="right", Origin=site.origin)
    assert site("POST", "/api/stop", '{"mode":"ENTRY_BLOCK"}', **ok).status == 202
    assert pending_stop(site.dir) == "ENTRY_BLOCK"
    assert site("POST", "/api/stop", '{"mode":"KILL"}', **ok).status == 202
    assert pending_stop(site.dir) == "KILL"


@pytest.mark.parametrize("body", ['{"mode":"RESET"}', '{"mode":"START"}', "[]", "x", "{}", '{"mode":["KILL"]}', "9" * 300])
def test_nothing_else_can_be_requested(site, body):
    assert site("POST", "/api/stop", body, X_Titan_Key="right", Origin=site.origin).status == 400
    assert pending_stop(site.dir) is None


def test_stop_from_another_page_is_refused(site):
    body = '{"mode":"KILL"}'
    assert site("POST", "/api/stop", body, X_Titan_Key="right", Origin="http://evil.example").status == 403
    assert site("POST", "/api/stop", body, X_Titan_Key="right").status == 403
    assert site("POST", "/api/stop", body, Origin=site.origin).status == 403
    assert pending_stop(site.dir) is None


def test_no_other_routes(site):
    assert site("POST", "/", "{}").status == site("GET", "/data/titan.db").status == 404
    assert PAGE.exists()
