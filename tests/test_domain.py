import pytest
from click.testing import CliRunner

from creme import agent, setup
from creme.config import Workspace


@pytest.fixture
def public(env):
    _, cfg = env
    return Workspace({**cfg, "domain": "dev.example.com"})


def test_local_names_stay_as_they_were(env):
    ws = Workspace(env[1])
    assert ws.site_name("shop") == ws.site_name("shop.creme") == "shop.creme"
    assert ws.url("shop.creme") == "http://shop.creme"
    assert ws.side_host("shop.creme", "john") == "john.shop.creme"


def test_public_names(public):
    assert public.site_name("shop") == public.site_name("shop.dev.example.com") == "shop.dev.example.com"
    assert public.url("shop.dev.example.com") == "https://shop.dev.example.com"
    assert public.side_host("shop.dev.example.com", "john") == "shop--john.dev.example.com"
    assert public.label("shop.creme") == "shop"
    assert "https://<name>.dev.example.com" in agent.template("CLAUDE.md", public)


def test_longest_public_side_host_fits_a_dns_label(public):
    host = public.side_host(public.site_name("a" * 40), "b" * 60)
    assert len(host.split(".")[0]) <= 63


@pytest.mark.parametrize("name", ["a.b", "Shop", "-shop", "shop--john", "a" * 41, "shop\n{"])
def test_bad_public_names_stop(public, name):
    with pytest.raises(SystemExit):
        public.site_name(name)


class Mac:
    name = "macos"


def test_domain_is_only_for_linux(env, monkeypatch):
    monkeypatch.setattr(setup, "detect", lambda: Mac)
    monkeypatch.setattr(setup, "out", lambda *a, **k: "")
    r = CliRunner().invoke(setup.init, ["--yes", "--print-sudo", "--domain", "dev.example.com"])
    assert r.exit_code == 1 and "Linux servers" in r.output
