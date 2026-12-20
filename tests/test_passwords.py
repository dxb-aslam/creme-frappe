import json

from creme import benches
from creme.config import Workspace


def test_public_sites_get_their_own_password(env):
    _, cfg = env
    assert benches.new_admin_password(Workspace(cfg)) == "admin"
    ws = Workspace({**cfg, "domain": "dev.example.com"})
    one, two = benches.new_admin_password(ws), benches.new_admin_password(ws)
    assert one != two and len(one) >= 24


def test_password_is_saved_for_the_owner_only(tmp_path):
    f = tmp_path / "site_config.json"
    f.write_text(json.dumps({"db_name": "x"}))
    benches.save_admin_password(f, "pw")
    assert json.loads(f.read_text()) == {"db_name": "x", "admin_password": "pw"}
    assert f.stat().st_mode & 0o777 == 0o600
