"""Portalen (dodex.se): bygget ska fungera utan nätverk för verktyg i det här repot."""

import json
import sys
from pathlib import Path

import pytest

ROT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROT / "portal"))
import bygg  # noqa: E402


def test_portalen_byggs(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "rangebysofia-ux/dodex")
    data = json.loads((ROT / "portal" / "verktyg.json").read_text(encoding="utf-8"))
    egna = [v for v in data["verktyg"] if v.get("repo") == "rangebysofia-ux/dodex" and v.get("status") != "kommer"]
    assert egna, "minst ett verktyg från det här repot ska finnas med som exempel"
    monkeypatch.setattr(bygg, "hamta", lambda url: pytest.fail(f"bygget ska inte hämta från nätet här: {url}"))
    for v in data["verktyg"]:  # verktyg i andra repon hoppas över i testet
        if v.get("repo") not in (None, "rangebysofia-ux/dodex"):
            v["status"] = "kommer"
    kopia = tmp_path / "portal"
    for del_ in ("gemensamt", "mallar"):
        (kopia / del_).mkdir(parents=True)
        for f in (ROT / "portal" / del_).iterdir():
            (kopia / del_ / f.name).write_bytes(f.read_bytes())
    (kopia / "verktyg.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(bygg, "PORTAL", kopia)

    ut = tmp_path / "_site"
    bygg.bygg(ut)
    start = (ut / "index.html").read_text(encoding="utf-8")
    assert (ut / "CNAME").read_text().strip() == "dodex.se"
    for v in egna:
        assert f'href="/{v["id"]}/"' in start
        ram = (ut / v["id"] / "index.html").read_text(encoding="utf-8")
        assert "<iframe" in ram and 'href="/"' in ram
    assert (ut / "schema-light" / "app.html").read_bytes() == (ROT / "light" / "schema-light.html").read_bytes()
    assert "Kommer snart" in start


@pytest.mark.parametrize("andring, fel", [
    ({"id": "Med Mellanslag"}, "id får bara"),
    ({"typ": "okand"}, "typ måste"),
    ({"fil": "../hemligt"}, "får inte innehålla"),
])
def test_felaktig_verktygslista_ger_svenskt_fel(andring, fel):
    v = {"id": "x", "namn": "X", "typ": "fil", "repo": "a/b", "fil": "index.html"} | andring
    with pytest.raises(SystemExit, match=fel):
        bygg.kontrollera({"verktyg": [v]})
