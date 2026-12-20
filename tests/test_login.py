import pytest

from creme import access, frappe_py


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(access, "ensure_up", lambda *a, **k: None)
    monkeypatch.setattr(access, "detect", lambda: type("P", (), {"open_url": staticmethod(lambda u: False)}))
    monkeypatch.setattr(frappe_py, "call", lambda ws, site, body, **a: seen.append((body, a)) or "abc")
    return seen


def test_public_login_link_is_one_time(public, calls, capsys):
    site = public.site_name("shop")
    public.sites = {site: {"bench": "b1"}}
    access.login(public, site, "Administrator")
    out = capsys.readouterr().out
    assert f"https://{site}/api/method/frappe.www.login.login_via_key?key=abc" in out
    assert "sid=" not in out
    assert calls == [(frappe_py.LOGIN_KEY, {"user": "Administrator", "seconds": 600})]
