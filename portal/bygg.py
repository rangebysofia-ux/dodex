"""Bygger Dodex-portalen (dodex.se) till mappen _site.

Läser portal/verktyg.json, hämtar varje verktyg från sitt repo och lägger
det i en ram med Dodex-listen överst. Verktygen ändras aldrig: de kopieras
som de är.

Körs automatiskt av GitHub (.github/workflows/portal.yml). Du kan också
provköra på egen dator:

    python portal/bygg.py
    python -m http.server -d _site 8080      # öppna http://localhost:8080

Bara Pythons standardbibliotek används, inga beroenden.
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path
from string import Template

PORTAL = Path(__file__).resolve().parent
ROT = PORTAL.parent
TYPER = {"fil", "mapp", "lank"}
STATUSAR = {"klar": "", "beta": "Beta", "kommer": "Kommer snart"}


def varna(text: str) -> None:
    # ::warning:: syns som en gul ruta i GitHub Actions
    print(f"::warning::{text}" if os.environ.get("GITHUB_ACTIONS") else f"VARNING: {text}")


def eget_repo() -> str:
    """Repot som portalen själv ligger i, t.ex. rangebysofia-ux/dodex."""
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    try:
        url = subprocess.run(["git", "-C", str(ROT), "remote", "get-url", "origin"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""
    m = re.search(r"([\w.-]+/[\w.-]+?)(?:\.git)?$", url)
    return m.group(1) if m else ""


def hamta(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "dodex-portal"})
    token = os.environ.get("PORTAL_TOKEN")  # behövs bara för privata repon
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as svar:
        return svar.read()


def kontrollera(data: dict) -> list[dict]:
    fel, sedda = [], set()
    for i, v in enumerate(data.get("verktyg", []), 1):
        namn = v.get("namn") or f"verktyg nr {i}"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", v.get("id", "")):
            fel.append(f"{namn}: id får bara innehålla små bokstäver a–z, siffror och bindestreck.")
        if v.get("id") in sedda or v.get("id") == "gemensamt":
            fel.append(f"{namn}: id \"{v.get('id')}\" används redan.")
        sedda.add(v.get("id"))
        if v.get("typ") not in TYPER:
            fel.append(f"{namn}: typ måste vara fil, mapp eller lank.")
        if v.get("status", "klar") not in STATUSAR:
            fel.append(f"{namn}: status måste vara klar, beta eller kommer.")
        for falt in {"fil": ["repo", "fil"], "mapp": ["repo", "mapp"], "lank": ["adress"]}.get(v.get("typ"), []):
            if not v.get(falt):
                fel.append(f"{namn}: fältet \"{falt}\" saknas.")
        if ".." in (v.get("fil", "") + v.get("mapp", "")):
            fel.append(f"{namn}: sökvägen får inte innehålla \"..\".")
    if fel:
        sys.exit("Fel i portal/verktyg.json:\n  " + "\n  ".join(fel))
    return data["verktyg"]


def hamta_fil(v: dict, mal: Path) -> str:
    """Ett verktyg som är en enda HTML-fil. Returnerar adressen till appen."""
    mal.mkdir(parents=True, exist_ok=True)
    lokal = ROT / v["fil"]
    if v["repo"] == eget_repo() and lokal.is_file():
        shutil.copyfile(lokal, mal / "app.html")
    else:
        url = f"https://raw.githubusercontent.com/{v['repo']}/{v.get('gren', 'main')}/{v['fil']}"
        (mal / "app.html").write_bytes(hamta(url))
    return f"/{v['id']}/app.html"


def hamta_mapp(v: dict, mal: Path) -> str:
    """Ett verktyg som är en mapp med flera filer (en statisk webbplats)."""
    app = mal / "app"
    mapp = v["mapp"].strip("/")
    lokal = ROT / mapp
    if v["repo"] == eget_repo() and lokal.is_dir():
        shutil.copytree(lokal, app, dirs_exist_ok=True)
    else:
        url = f"https://api.github.com/repos/{v['repo']}/tarball/{v.get('gren', 'main')}"
        with tarfile.open(fileobj=io.BytesIO(hamta(url)), mode="r:gz") as arkiv:
            for post in arkiv.getmembers():
                delar = post.name.split("/", 1)  # första nivån är repo-namn-och-commit
                if len(delar) < 2 or not (post.isfile() and (delar[1] + "/").startswith(mapp + "/")):
                    continue
                rel = delar[1][len(mapp):].lstrip("/")
                if not rel or ".." in Path(rel).parts:
                    continue
                ut = app / rel
                ut.parent.mkdir(parents=True, exist_ok=True)
                ut.write_bytes(arkiv.extractfile(post).read())
    start = v.get("start", "index.html")
    if not (app / start).is_file():
        raise FileNotFoundError(f"{mapp}/{start} finns inte i {v['repo']}")
    return f"/{v['id']}/app/{start}"


def bygg(ut: Path) -> None:
    data = json.loads((PORTAL / "verktyg.json").read_text(encoding="utf-8"))
    verktyg = kontrollera(data)
    p = data["portal"]
    e = {k: html.escape(str(val)) for k, val in p.items()}
    e["namn_versal"] = e["namn"].upper()

    if ut.exists():
        shutil.rmtree(ut)
    shutil.copytree(PORTAL / "gemensamt", ut / "gemensamt")

    # 1. Hämta verktygen
    adress = {}
    for v in verktyg:
        if v.get("status", "klar") == "kommer":
            continue
        if v["typ"] == "lank":
            adress[v["id"]] = v["adress"]
            continue
        try:
            hamtare = hamta_fil if v["typ"] == "fil" else hamta_mapp
            adress[v["id"]] = hamtare(v, ut / v["id"])
            print(f"Hämtade {v['namn']}")
        except Exception as fel:  # ett trasigt verktyg ska inte stoppa hela portalen
            varna(f"{v['namn']} kunde inte hämtas och visas inte: {fel}")
            shutil.rmtree(ut / v["id"], ignore_errors=True)

    # 2. Ramsida per verktyg med gemensam navigering
    ram = Template((PORTAL / "mallar" / "verktyg.html").read_text(encoding="utf-8"))
    inbyggda = [v for v in verktyg if v["id"] in adress and v["typ"] != "lank"]
    for v in inbyggda:
        meny = "\n".join(
            f'      <option value="/{a["id"]}/"{" selected" if a is v else ""}>{html.escape(a["namn"])}</option>'
            for a in inbyggda)
        (ut / v["id"] / "index.html").write_text(ram.substitute(
            e, verktyg_namn=html.escape(v["namn"]), app_adress=html.escape(adress[v["id"]]), meny=meny),
            encoding="utf-8")

    # 3. Startsidan med ett kort per verktyg, grupperat per kategori
    grupper: dict[str, list[str]] = {}
    for v in verktyg:
        status = v.get("status", "klar")
        etikett = STATUSAR[status]
        n, kort = html.escape(v["namn"]), html.escape(v.get("kort", ""))
        if v["id"] not in adress:
            text = etikett or "Inte tillgängligt just nu"
            el = (f'<div class="kort kommer"><h3>{n}</h3><p>{kort}</p>'
                  f'<div class="fot"><span class="etikett kommer">{html.escape(text)}</span></div></div>')
        else:
            extern = v["typ"] == "lank"
            href = html.escape(adress[v["id"]] if extern else f"/{v['id']}/")
            mal = ' target="_blank" rel="noopener"' if extern else ""
            et = f'<span class="etikett">{etikett}</span>' if etikett else "<span></span>"
            el = (f'<a class="kort" href="{href}"{mal}><h3>{n}</h3><p>{kort}</p>'
                  f'<div class="fot">{et}<span class="oppna">Öppna{" ↗" if extern else " →"}</span></div></a>')
        grupper.setdefault(v.get("kategori", "Verktyg"), []).append(el)
    kategorier = "\n".join(
        f'  <section class="kategori"><h2>{html.escape(k)}</h2>\n    <div class="kort-rutnat">\n      '
        + "\n      ".join(kort) + "\n    </div>\n  </section>"
        for k, kort in grupper.items())
    start = Template((PORTAL / "mallar" / "start.html").read_text(encoding="utf-8"))
    (ut / "index.html").write_text(start.substitute(e, kategorier=kategorier), encoding="utf-8")
    (ut / "404.html").write_text(start.substitute(
        e, kategorier='  <section class="kategori"><h2>Sidan finns inte</h2>'
                      '<p><a href="/">Till alla verktyg</a></p></section>'), encoding="utf-8")

    # 4. Filer som GitHub Pages behöver
    (ut / "CNAME").write_text(p["doman"] + "\n", encoding="utf-8")  # egen domän
    (ut / ".nojekyll").write_text("", encoding="utf-8")             # visa filerna som de är
    print(f"Klart: {len(adress)} verktyg i {ut}")


if __name__ == "__main__":
    bygg(Path(sys.argv[1]) if len(sys.argv) > 1 else ROT / "_site")
