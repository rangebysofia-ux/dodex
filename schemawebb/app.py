"""Webbtjänst för schemasystemet.

Starta lokalt:
    uvicorn schemawebb.app:app --port 8000

Miljövariabler:
    SCHEMA_LOSENORD   gemensamt lösenord (roll schemaläggare). Krävs för första inloggningen utanför lokalt demoläge.
    SCHEMA_LOKAL_DEMO 1 tillåter lokal demo utan lösenord när konton saknas. Avstängt på Render. Konton med roller skapas i gränssnittet; det första
                      kontot blir chef. Chefen hanterar kontona (docs/godkant-schema.md).
    SCHEMA_GODKANNARE "alla" (standard): alla inloggade får godkänna och aktivera scheman. "chef": bara chefer.
    SCHEMA_HEMLIGHET  nyckel för att signera inloggningen. Utan värde härleds den från lösenordet.
    SCHEMA_DATA       katalog för databasen (standard ./data).
    SCHEMA_MAX_TID    högsta antal sekunder per optimeringssteg (standard 60).
    SCHEMA_EXEMPEL    katalog med exempelfall (standard tests/fall).
    ANTHROPIC_API_KEY nyckel för schemaassistenten (console.anthropic.com). Utan den är assistenten avstängd.
    SCHEMA_ASSISTENT_MODELL  Claude-modell för assistenten (standard claude-opus-5-5).
"""
import base64
from collections import defaultdict
import copy
import hashlib
import hmac
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import date, timedelta
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from schemamotor import explain, export, validate
from schemamotor import omplanering
from schemamotor import analys as analysmotor
from schemamotor.balans import balans as rakna_balans
from schemamotor.build import IndataFel, forbered, los
from schemamotor.justera import justera
from schemamotor.modell import kontrollera_indata
from schemamotor.onskemal import beskriv, kontrollera as kontrollera_onskemal
from schemawebb import db, grund

STATISK = Path(__file__).resolve().parent / "statisk"
FALL = next((f for f in (Path(os.environ.get("SCHEMA_EXEMPEL", "")),
                          Path(__file__).resolve().parent.parent / "tests" / "fall",
                          Path.cwd() / "tests" / "fall") if str(f) != "." and f.is_dir()), Path("tests/fall"))
KAKA = "schema_inloggning"
GILTIG_S = 30 * 24 * 3600
MAX_TID = float(os.environ.get("SCHEMA_MAX_TID", 60))

# En lösning i taget, så att lösaren får alla kärnor. Skapas när appen startar.
korare = None
omplanerare = None  # Smart Repair i en egen kö, så att en lång schemaläggning inte blockerar omplaneringen


# ---------------------------------------------------------------- inloggning

def _losenord():
    return os.environ.get("SCHEMA_LOSENORD", "")


def _nyckel():
    h = os.environ.get("SCHEMA_HEMLIGHET")
    if not h and _losenord():
        h = "schemasystem:" + _losenord()
    if not h:
        # konton utan gemensamt lösenord och utan SCHEMA_HEMLIGHET: en slumpad nyckel som sparas bredvid databasen
        fil = db.sokvag().parent / "hemlighet"
        fil.parent.mkdir(parents=True, exist_ok=True)
        if not fil.exists():
            fil.write_text(os.urandom(32).hex())
        h = fil.read_text().strip()
    return hashlib.sha256(h.encode()).digest()


def _signera(utgang: int, namn: str = "", roll: str = "") -> str:
    data = (f"{utgang}|{namn}|{roll}" if namn else str(utgang)).encode()
    sig = hmac.new(_nyckel(), data, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(data + b"." + sig).decode()


def _token(token: Optional[str]):
    """(namn eller None) för en giltig inloggning, annars False."""
    if not token:
        return False
    try:
        ra = base64.urlsafe_b64decode(token.encode())
        data, punkt, sig = ra[:-33], ra[-33:-32], ra[-32:]  # signaturen är 32 byte
        if punkt != b".":
            return False
        if not hmac.compare_digest(sig, hmac.new(_nyckel(), data, hashlib.sha256).digest()):
            return False
        delar = data.decode().split("|")
        if int(delar[0]) <= time.time():
            return False
        return delar[1] if len(delar) > 1 and delar[1] else None
    except Exception:
        return False


def _giltig(token: Optional[str]) -> bool:
    return _token(token) is not False


# Lösenord för konton: PBKDF2-SHA256 med salt (standardbiblioteket, inget nytt beroende).
def _hasha(losenord: str, salt: Optional[bytes] = None, varv: int = 200_000) -> str:
    salt = salt or os.urandom(16)
    return f"pbkdf2${varv}${salt.hex()}${hashlib.pbkdf2_hmac('sha256', losenord.encode(), salt, varv).hex()}"


def _stammer(losenord: str, lagrat: str) -> bool:
    try:
        _, varv, salt, h = lagrat.split("$")
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", losenord.encode(), bytes.fromhex(salt), int(varv)).hex(), h)
    except Exception:
        return False


def _kravs() -> bool:
    return (os.environ.get("SCHEMA_LOKAL_DEMO") != "1" or bool(os.environ.get("RENDER"))
            or bool(_losenord()) or db.antal_anvandare() > 0)


def _session(request: Request):
    """Vem som är inloggad: {"anvandare", "roll"} eller None."""
    if not _kravs():
        return {"anvandare": None, "roll": "chef"}  # egen dator utan lösenord och utan konton
    t = _token(request.cookies.get(KAKA))
    if t is False:
        return None
    if t is None:  # gemensamt lösenord
        return {"anvandare": None, "roll": "schemalaggare"} if _losenord() else None
    u = db.anvandare(t)
    return {"anvandare": u["namn"], "roll": u["roll"]} if u else None


def inloggad(request: Request):
    s = _session(request)
    if s is None:
        raise HTTPException(401, "Logga in först.")
    return s


def _far_godkanna(s) -> bool:
    """Alla inloggade får godkänna (användarens beslut 2026-11-08), om inte SCHEMA_GODKANNARE=chef."""
    return s is not None and (os.environ.get("SCHEMA_GODKANNARE", "alla") != "chef" or s["roll"] == "chef")


def chef(request: Request):
    s = inloggad(request)
    if s["roll"] != "chef":
        raise HTTPException(403, "Bara en chef kan göra det här. Logga in med ett chefskonto.")
    return s


# ---------------------------------------------------------------- körning

def _kor(kid: int, tid_s: float):
    k = db.korning(kid)
    if k is None:
        return
    indata = k["indata"]
    start = time.time()
    db.uppdatera_korning(kid, status="kör", steg="Lägger schemat")
    try:
        res = los(forbered(copy.deepcopy(indata)), tid_s, min(8, os.cpu_count() or 1), tyst=True)
        falt = {"resultat": res}
        if res["status"] == "OK":
            db.uppdatera_korning(kid, steg="Granskar schemat")
            falt["granskning"] = validate.kontrollera(copy.deepcopy(indata), res)
        else:
            db.uppdatera_korning(kid, steg="Letar efter regler som krockar")
            falt["forklaring"], _ = explain.forklara(forbered(copy.deepcopy(indata)), tid_s)
            # Krockar ett krav (önskemål eller aktivitet som måste genomföras) läggs schemat ändå, med kraven som
            # starka önskemål, så att det finns ett schema att öppna. Avtal och lag ändras aldrig.
            krockar = [k for k in falt["forklaring"].get("konflikt", []) if k["regel"] in ("KRAV", "AKTIVITET")]
            if krockar:
                db.uppdatera_korning(kid, steg="Lägger schemat med kraven som önskemål")
                mjuk = avslappna_krav(indata)
                res2 = los(forbered(copy.deepcopy(mjuk)), tid_s, min(8, os.cpu_count() or 1), tyst=True)
                if res2["status"] == "OK":
                    res2["avslappnade_krav"] = [{"grupp": k["grupp"], "regel": k["regel"], "person": k["person"], "text": k["text"]}
                                                for k in krockar]
                    falt.update(resultat=res2, granskning=validate.kontrollera(copy.deepcopy(mjuk), res2), indata=mjuk)
        db.uppdatera_korning(kid, status="klar", steg=None, sekunder=round(time.time() - start, 1), **falt)
    except IndataFel as e:
        db.uppdatera_korning(kid, status="fel", steg=None, fel=f"Fel i indata: {e}")
    except Exception as e:  # visas för användaren i stället för att körningen hänger
        db.uppdatera_korning(kid, status="fel", steg=None, fel=f"Oväntat fel: {type(e).__name__}: {e}")


def avslappna_krav(indata):
    """Kopia av indata där alla krav (önskemål och aktiviteter) blir starka önskemål. Avtal och lag rörs inte."""
    mjuk = copy.deepcopy(indata)
    for o in mjuk.get("onskemal") or []:
        if o.get("krav"):
            o["krav"] = False
            o["vikt"] = 10
            o["kommentar"] = ((o.get("kommentar") or "") + " (krav som krockade, lagt som starkt önskemål)").strip()
    for a in mjuk.get("aktiviteter") or []:
        if a.get("krav"):
            a["krav"] = False
    return mjuk


def _forhandskontroll(indata):
    """Fel, balans och varningar för önskemål – allt som går att räkna utan lösaren."""
    fel = kontrollera_indata(indata)
    if fel:
        return {"fel": fel, "balans": None, "onskemal": []}
    try:
        bal = rakna_balans(copy.deepcopy(indata))
        onsk = kontrollera_onskemal(copy.deepcopy(indata))
    except IndataFel as e:
        return {"fel": [str(e)], "balans": None, "onskemal": []}
    beskrivningar = {o.get("id") or f"O{i + 1}": beskriv({**o, "id": o.get("id") or f"O{i + 1}"})
                     for i, o in enumerate(indata.get("onskemal", []))}
    return {"fel": [], "balans": bal, "onskemal": onsk, "onskemal_text": beskrivningar}


# ---------------------------------------------------------------- app

@asynccontextmanager
async def livstid(app):
    global korare
    db.anslut()
    grund.vid_start()  # förskolorna som grund, en gång (schemawebb/grund.py)
    korare = ThreadPoolExecutor(max_workers=1, thread_name_prefix="losare")
    global omplanerare
    omplanerare = ThreadPoolExecutor(max_workers=1, thread_name_prefix="omplanering")
    yield
    korare.shutdown(wait=False, cancel_futures=True)
    omplanerare.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="Schemasystem", lifespan=livstid, docs_url=None, redoc_url=None)


@app.middleware("http")
async def sakerhet(request: Request, call_next):
    svar = await call_next(request)
    svar.headers["X-Content-Type-Options"] = "nosniff"
    svar.headers["X-Frame-Options"] = "DENY"
    svar.headers["Referrer-Policy"] = "same-origin"
    svar.headers["Cache-Control"] = "no-store"
    return svar


class Inloggning(BaseModel):
    losenord: str
    anvandare: Optional[str] = None


@app.get("/api/session")
def session(request: Request):
    s = _session(request)
    return {"kravs": _kravs(), "inloggad": s is not None, "anvandare": s and s["anvandare"], "roll": s and s["roll"],
            "konton": db.antal_anvandare() > 0, "gemensamt": bool(_losenord()), "far_godkanna": _far_godkanna(s)}


@app.post("/api/logga-in")
def logga_in(data: Inloggning, request: Request, response: Response):
    namn = (data.anvandare or "").strip()
    if namn:
        u = db.anvandare(namn)
        if not u or not _stammer(data.losenord, u["losenord"]):
            time.sleep(1)
            raise HTTPException(401, "Fel användarnamn eller lösenord.")
        token = _signera(int(time.time()) + GILTIG_S, u["namn"], u["roll"])
    else:
        if not _kravs():
            return {"ok": True}
        if not _losenord():
            raise HTTPException(401, "Ange ditt användarnamn.")
        if not hmac.compare_digest(data.losenord.encode(), _losenord().encode()):
            time.sleep(1)
            raise HTTPException(401, "Fel lösenord.")
        token = _signera(int(time.time()) + GILTIG_S)
    response.set_cookie(KAKA, token, max_age=GILTIG_S, httponly=True,
                        samesite="strict", secure=request.url.scheme == "https"
                        or request.headers.get("x-forwarded-proto") == "https")
    return {"ok": True}


# ---------------------------------------------------------------- konton och roller

class KontoIn(BaseModel):
    namn: str = Field(min_length=2, max_length=40, pattern=r"^[\w.@-]+$")
    losenord: str = Field(min_length=10, max_length=200)
    roll: Literal["chef", "schemalaggare"] = "schemalaggare"


@app.get("/api/anvandare")
def lista_anvandare(request: Request):
    s = inloggad(request)
    if db.antal_anvandare() and s["roll"] != "chef":
        raise HTTPException(403, "Bara en chef kan se kontona.")
    # enhetsavgränsning per konto (tom lista = alla enheter; gäller Smart Repair)
    return [{**u, "enheter": db.anvandarens_enheter(u["namn"])} for u in db.anvandare_lista()]


@app.post("/api/anvandare", status_code=201)
def skapa_anvandare(k: KontoIn, request: Request):
    s = inloggad(request)
    forsta = db.antal_anvandare() == 0
    if not forsta and s["roll"] != "chef":
        raise HTTPException(403, "Bara en chef kan skapa konton.")
    if db.anvandare(k.namn):
        raise HTTPException(409, "Det finns redan ett konto med det namnet.")
    db.skapa_anvandare(k.namn, _hasha(k.losenord), "chef" if forsta else k.roll)  # det första kontot blir chef
    return {"ok": True, "roll": "chef" if forsta else k.roll}


@app.delete("/api/anvandare/{namn}")
def ta_bort_anvandare(namn: str, request: Request):
    chef(request)
    u = db.anvandare(namn)
    if not u:
        raise HTTPException(404, "Kontot finns inte.")
    if u["roll"] == "chef" and db.antal_anvandare("chef") == 1:
        raise HTTPException(409, "Det sista chefskontot kan inte tas bort.")
    db.ta_bort_anvandare(namn)
    return {"ok": True}


class BytLosenord(BaseModel):
    gammalt: str
    nytt: str = Field(min_length=10, max_length=200)


@app.post("/api/anvandare/losenord")
def byt_losenord(b: BytLosenord, request: Request):
    s = inloggad(request)
    u = s["anvandare"] and db.anvandare(s["anvandare"])
    if not u:
        raise HTTPException(409, "Logga in med ditt eget konto för att byta lösenord.")
    if not _stammer(b.gammalt, u["losenord"]):
        time.sleep(1)
        raise HTTPException(401, "Det nuvarande lösenordet stämmer inte.")
    db.byt_losenord(u["namn"], _hasha(b.nytt))
    return {"ok": True}


@app.post("/api/logga-ut")
def logga_ut(response: Response):
    response.delete_cookie(KAKA)
    return {"ok": True}


class EnhetIn(BaseModel):
    namn: str
    indata: dict
    org: Optional[str] = None  # plats i organisationsstrukturen; utelämnad = behåll vid ändring
    farg: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")  # enhetens egen färg, annars verksamhetens


def _tillatna_enheter(session):
    if session["roll"] == "chef" or not session["anvandare"]:
        return []
    return db.anvandarens_enheter(session["anvandare"])


def _behorig(request: Request, eid: int):
    s = inloggad(request)
    tillatna = _tillatna_enheter(s)
    if tillatna and eid not in tillatna:
        raise HTTPException(403, "Ditt konto har inte behörighet till den här enheten.")
    if not db.enhet(eid):
        raise HTTPException(404, "Enheten finns inte.")
    return s


def _behorig_korning(request: Request, kid: int):
    inloggad(request)
    enhet_id = db.korningens_enhet(kid)
    if enhet_id is None:
        raise HTTPException(404, "Körningen finns inte.")
    return _behorig(request, enhet_id)


@app.get("/api/enheter", dependencies=[Depends(inloggad)])
def lista_enheter(request: Request):
    tillatna = _tillatna_enheter(inloggad(request))
    return [e for e in db.enheter() if not tillatna or e["id"] in tillatna]


@app.post("/api/enheter", dependencies=[Depends(inloggad)], status_code=201)
def ny_enhet(e: EnhetIn):
    return {"id": db.skapa_enhet(e.namn.strip() or "Ny enhet", e.indata, e.org, e.farg)}


@app.get("/api/enheter/{eid}", dependencies=[Depends(_behorig)])
def hamta_enhet(eid: int):
    e = db.enhet(eid)
    if not e:
        raise HTTPException(404, "Enheten finns inte.")
    # det godkända schema som gäller i dag, och ett som börjar gälla senare
    idag = date.today().isoformat()
    akt = db.aktiveringar(eid)
    e["aktivt"] = next((a for a in akt if a["fran_datum"] <= idag), None)
    e["kommande"] = next((a for a in reversed(akt) if a["fran_datum"] > idag), None)
    return e


@app.put("/api/enheter/{eid}", dependencies=[Depends(_behorig)])
def spara_enhet(eid: int, e: EnhetIn):
    if not db.spara_enhet(eid, e.namn.strip() or "Namnlös enhet", e.indata, *(() if "org" not in e.model_fields_set else (e.org,))):
        raise HTTPException(404, "Enheten finns inte.")
    return {"ok": True}


# ---------------------------------------------------------------- organisationsstruktur (docs/organisation.md)

class OrgNod(BaseModel):
    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9-]+$")
    namn: str = Field(min_length=1, max_length=80)
    forelder: Optional[str] = None
    farg: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")  # gruppens färg; enheterna under ärver den


class OrganisationIn(BaseModel):
    noder: list[OrgNod] = Field(max_length=500)


@app.get("/api/organisation", dependencies=[Depends(inloggad)])
def hamta_organisation():
    return {"noder": db.installning("organisation")}  # None = startstrukturen i organisation.js


@app.put("/api/organisation", dependencies=[Depends(inloggad)])
def spara_organisation(o: OrganisationIn):
    ids = {n.id for n in o.noder}
    if len(ids) != len(o.noder):
        raise HTTPException(422, "Samma grupp finns två gånger.")
    if any(n.forelder and n.forelder not in ids for n in o.noder):
        raise HTTPException(422, "En grupp ligger under en grupp som inte finns.")
    for n in o.noder:  # ingen grupp får ligga under sig själv
        x, varv = n, 0
        while x.forelder and varv < 50:
            x = next(y for y in o.noder if y.id == x.forelder); varv += 1
        if varv >= 50:
            raise HTTPException(422, "Strukturen går i cirkel.")
    gamla = {n["id"]: n for n in (db.installning("organisation") or [])}
    for gid, n in gamla.items():  # borttagna grupper: enheterna flyttas upp ett steg
        if gid not in ids:
            db.flytta_alla(gid, n.get("forelder") if n.get("forelder") in ids else None)
    db.satt_installning("organisation", [n.model_dump() for n in o.noder])
    return {"ok": True}


class AktTyp(BaseModel):
    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9-]+$")
    namn: str = Field(min_length=1, max_length=60)
    typ: Literal["apt", "utbildning", "mote", "studier", "dokumentation", "handledning", "annat"] = "annat"
    farg: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")


class AktTyperIn(BaseModel):
    typer: list[AktTyp] = Field(max_length=200)


@app.get("/api/aktivitetstyper", dependencies=[Depends(inloggad)])
def hamta_aktivitetstyper():
    return {"typer": db.installning("aktivitetstyper")}  # None = standardtyperna i organisation.js


@app.put("/api/aktivitetstyper", dependencies=[Depends(inloggad)])
def spara_aktivitetstyper(a: AktTyperIn):
    if len({t.id for t in a.typer}) != len(a.typer):
        raise HTTPException(422, "Samma aktivitetstyp finns två gånger.")
    db.satt_installning("aktivitetstyper", [t.model_dump() for t in a.typer])
    return {"ok": True}


class KompetensIn(BaseModel):
    id: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")
    namn: str = Field(min_length=1, max_length=80)
    kort: Optional[str] = Field(None, max_length=6)
    farg: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")


class KompetenserIn(BaseModel):
    kompetenser: list[KompetensIn] = Field(max_length=200)


@app.get("/api/kompetenser", dependencies=[Depends(inloggad)])
def hamta_kompetenser():
    return {"kompetenser": db.installning("kompetenser")}  # None = startlistan i kompetens.js


@app.put("/api/kompetenser", dependencies=[Depends(inloggad)])
def spara_kompetenser(k: KompetenserIn):
    if len({x.id for x in k.kompetenser}) != len(k.kompetenser):
        raise HTTPException(422, "Samma kompetens finns två gånger.")
    db.satt_installning("kompetenser", [x.model_dump() for x in k.kompetenser])
    return {"ok": True}


@app.post("/api/grund", dependencies=[Depends(inloggad)])
def lagg_in_grund():
    """Lägger in förskolorna och avdelningarna som saknas (schemawebb/grund_forskola.json)."""
    return grund.lagg_in()


@app.post("/api/grund/aldreomsorg", dependencies=[Depends(inloggad)])
def lagg_in_grund_aldre():
    """Lägger in äldreomsorgens områden och avdelningar som saknas (schemawebb/grund_aldreomsorg.json)."""
    return grund.lagg_in_aldre()


class FlyttaIn(BaseModel):
    org: Optional[str] = None


@app.post("/api/enheter/{eid}/flytta", dependencies=[Depends(_behorig)])
def flytta_enhet(eid: int, f: FlyttaIn):
    if not db.flytta_enhet(eid, f.org):
        raise HTTPException(404, "Enheten finns inte.")
    return {"ok": True}


class FargIn(BaseModel):
    farg: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")  # None = verksamhetens färg


@app.post("/api/enheter/{eid}/farg", dependencies=[Depends(_behorig)])
def farga_enhet(eid: int, f: FargIn):
    if not db.farga_enhet(eid, f.farg):
        raise HTTPException(404, "Enheten finns inte.")
    return {"ok": True}


@app.delete("/api/enheter/{eid}", dependencies=[Depends(_behorig)])
def radera_enhet(eid: int):
    if not db.ta_bort_enhet(eid):
        raise HTTPException(404, "Enheten finns inte.")
    return {"ok": True}


class IndataIn(BaseModel):
    indata: dict


@app.post("/api/kontrollera", dependencies=[Depends(inloggad)])
def kontrollera(d: IndataIn):
    return _forhandskontroll(d.indata)


class ExcelIn(BaseModel):
    fil_base64: str = Field(max_length=20_000_000)


@app.post("/api/bemanningsbalans/las", dependencies=[Depends(inloggad)])
def las_bemanningsbalans(d: ExcelIn):
    """Läs en ifylld bemanningsbalans (Excel-mallen). Filen sparas inte; namn ersätts med id-koder."""
    import io
    from schemamotor.bemanningsbalans import fran_excel
    try:
        delar, personal, meddelanden = fran_excel(io.BytesIO(base64.b64decode(d.fil_base64)))
    except Exception as e:  # noqa: BLE001 – felaktig fil ska ge ett begripligt svar
        raise HTTPException(400, f"Kunde inte läsa filen som en bemanningsbalans: {e}")
    return {"delar": delar, "personal": personal, "meddelanden": meddelanden}


class KorningIn(BaseModel):
    namn: Optional[str] = None
    tid_per_steg_s: Optional[float] = None
    # schemaalternativ: medarbetarstyrt, verksamhetsstyrt eller ekonomistyrt (se PROFILER i build.py)
    profil: Optional[Literal["standard", "medarbetare", "verksamhet", "ekonomi"]] = None


PROFILNAMN = {"medarbetare": "Medarbetarstyrt", "verksamhet": "Verksamhetsstyrt", "ekonomi": "Ekonomistyrt"}


@app.post("/api/enheter/{eid}/korningar", dependencies=[Depends(_behorig)], status_code=202)
def ny_korning(eid: int, k: KorningIn):
    e = db.enhet(eid)
    if not e:
        raise HTTPException(404, "Enheten finns inte.")
    indata = e["indata"]
    kontroll = _forhandskontroll(indata)
    if kontroll["fel"]:
        return JSONResponse({"fel": kontroll["fel"]}, status_code=422)
    tid_s = k.tid_per_steg_s or indata.get("losare", {}).get("tid_per_steg_s", 15)
    tid_s = max(1.0, min(MAX_TID, float(tid_s)))
    namn = (k.namn or "").strip() or f"Körning {len(db.korningar(eid)) + 1}"
    if k.profil and k.profil != "standard":
        indata = copy.deepcopy(indata)
        indata["losare"] = {**(indata.get("losare") or {}), "profil": k.profil}
        if not (k.namn or "").strip():
            namn = f"{PROFILNAMN[k.profil]} ({len(db.korningar(eid)) + 1})"
    kid = db.skapa_korning(eid, namn, indata, kontroll["balans"])
    korare.submit(_kor, kid, tid_s)
    return {"id": kid}


@app.get("/api/enheter/{eid}/korningar", dependencies=[Depends(_behorig)])
def lista_korningar(eid: int):
    return db.korningar(eid)


@app.get("/api/korningar/{kid}", dependencies=[Depends(_behorig_korning)])
def hamta_korning(kid: int):
    k = db.korning(kid)
    if not k:
        raise HTTPException(404, "Körningen finns inte.")
    k["godkand"] = db.aktivering_for(kid)
    return k


@app.delete("/api/korningar/{kid}", dependencies=[Depends(_behorig_korning)])
def radera_korning(kid: int):
    if db.aktivering_for(kid):
        raise HTTPException(409, "Ett godkänt schema är låst och kan inte tas bort.")
    if not db.ta_bort_korning(kid):
        raise HTTPException(404, "Körningen finns inte.")
    return {"ok": True}


# ---------------------------------------------------------------- godkänt och aktiverat schema

class AktiveraIn(BaseModel):
    fran_datum: date


@app.post("/api/korningar/{kid}/aktivera", status_code=201)
def aktivera_korning(kid: int, a: AktiveraIn, request: Request):
    """Ett schema godkänns och aktiveras från en måndag och låses (docs/godkant-schema.md). Alla inloggade får
    godkänna, om inte SCHEMA_GODKANNARE=chef."""
    s = _behorig_korning(request, kid)
    if not _far_godkanna(s):
        raise HTTPException(403, "Bara en chef kan godkänna scheman här. Logga in med ett chefskonto.")
    k = db.korning(kid)
    if not k:
        raise HTTPException(404, "Körningen finns inte.")
    if k["status"] != "klar" or (k.get("resultat") or {}).get("status") != "OK":
        raise HTTPException(409, "Bara ett färdigt schema kan godkännas.")
    brott = len((k.get("granskning") or {}).get("brott", []))
    if brott:
        raise HTTPException(409, f"Schemat har {brott} brott mot hårda regler och kan inte godkännas. Rätta dem först.")
    if db.aktivering_for(kid):
        raise HTTPException(409, "Schemat är redan godkänt.")
    if a.fran_datum.weekday() != 0:
        raise HTTPException(422, "Schemat aktiveras från en måndag.")
    av = s["anvandare"] or ("gemensamt lösenord" if _kravs() else "lokalt")
    db.aktivera(k["enhet_id"], kid, a.fran_datum.isoformat(), av)
    return db.aktivering_for(kid)


@app.get("/api/enheter/{eid}/aktiveringar", dependencies=[Depends(_behorig)])
def lista_aktiveringar(eid: int):
    return db.aktiveringar(eid)


def _filnamn(k, slut):
    bas = "".join(c if c.isalnum() or c in "-_" else "_" for c in (k["resultat"].get("enhet") or "schema"))
    return f"{bas}_{k['id']}.{slut}"


def _klar(kid):
    k = db.korning(kid)
    if not k:
        raise HTTPException(404, "Körningen finns inte.")
    if not k.get("resultat") or k["resultat"].get("status") != "OK":
        raise HTTPException(409, "Det finns inget färdigt schema att exportera.")
    return k


@app.post("/api/enheter/{eid}/manuell", dependencies=[Depends(_behorig)], status_code=201)
def manuell_korning(eid: int):
    """Ett tomt schema som användaren lägger själv. Passen räknas om och granskas när de läggs till."""
    e = db.enhet(eid)
    if not e:
        raise HTTPException(404, "Enheten finns inte.")
    indata = e["indata"]
    fel = kontrollera_indata(indata)
    if fel:
        return JSONResponse({"fel": fel}, status_code=422)
    N = indata["veckor"] * 7
    try:
        res = justera(copy.deepcopy(indata), {p["id"]: [None] * N for p in indata["personal"]})
    except IndataFel as err:
        return JSONResponse({"fel": [str(err)]}, status_code=422)
    g = validate.kontrollera(copy.deepcopy(indata), res)
    kid = db.skapa_korning(eid, f"Körning {len(db.korningar(eid)) + 1} (manuell)", indata, None)
    db.uppdatera_korning(kid, status="klar", steg=None, sekunder=0, resultat=res, granskning=g)
    return {"id": kid}


class ImporteradKorningIn(BaseModel):
    namn: str = Field(default="Importerat schema", max_length=200)
    indata: dict
    resultat: dict
    forvantade_vakanser: Optional[float] = None


@app.post("/api/enheter/{eid}/importerad-korning", dependencies=[Depends(_behorig)], status_code=201)
def importerad_korning(eid: int, k: ImporteradKorningIn):
    """Ett schema från en enhetsfil (docs/enhetsfil.md). Det granskas om här; filens egen granskning används inte."""
    if not db.enhet(eid):
        raise HTTPException(404, "Enheten finns inte.")
    if k.resultat.get("status") != "OK" or not isinstance(k.resultat.get("schema"), dict):
        return JSONResponse({"fel": ["Schemat i filen är inte färdigt och kan inte importeras."]}, status_code=422)
    try:
        g = validate.kontrollera(copy.deepcopy(k.indata), copy.deepcopy(k.resultat))
    except Exception:  # noqa: BLE001 – en trasig fil ska ge ett begripligt svar
        return JSONResponse({"fel": ["Schemat i filen gick inte att granska och importerades inte."]}, status_code=422)
    balans = {"forvantade_vakanser": k.forvantade_vakanser} if k.forvantade_vakanser is not None else None
    kid = db.skapa_korning(eid, k.namn.strip() or "Importerat schema", k.indata, balans)
    db.uppdatera_korning(kid, status="klar", steg=None, sekunder=0, resultat=k.resultat, granskning=g)
    return {"id": kid, "brott": len(g.get("brott", []))}


class JusteraIn(BaseModel):
    schemadata: dict = Field(alias="schema")
    namn: Optional[str] = None
    spara: bool = False


@app.post("/api/korningar/{kid}/justera", dependencies=[Depends(_behorig_korning)])
def justera_korning(kid: int, j: JusteraIn):
    """Räkna om ett handjusterat schema. Med spara=true blir det en ny körning; den gamla finns kvar."""
    k = db.korning(kid)
    if not k or k["status"] != "klar" or (k.get("resultat") or {}).get("status") != "OK":
        raise HTTPException(404, "Körningen finns inte eller har inget schema.")
    indata = k["indata"]
    try:
        res = justera(copy.deepcopy(indata), j.schemadata, k["resultat"])
    except IndataFel as e:
        return JSONResponse({"fel": [str(e)]}, status_code=422)
    g = validate.kontrollera(copy.deepcopy(indata), res)
    if not j.spara:
        return {"resultat": res, "granskning": g}
    namn = (j.namn or "").strip() or f"{k['namn']} (justerad)"
    ny = db.skapa_korning(k["enhet_id"], namn, indata, k.get("balans"))
    db.uppdatera_korning(ny, status="klar", steg=None, sekunder=0, resultat=res, granskning=g)
    return {"id": ny}


@app.get("/api/korningar/{kid}/excel", dependencies=[Depends(_behorig_korning)])
def excel(kid: int):
    k = _klar(kid)
    return Response(export.excel(k["resultat"], k.get("granskning"), k.get("indata")),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{_filnamn(k, "xlsx")}"'})


@app.get("/api/korningar/{kid}/pdf", dependencies=[Depends(_behorig_korning)])
def pdf(kid: int):
    k = _klar(kid)
    return Response(export.pdf(k["resultat"], k.get("granskning"), k.get("indata")), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{_filnamn(k, "pdf")}"'})


class GranskaIn(BaseModel):
    indata: dict
    schemadata: dict = Field(alias="schema")


@app.post("/api/granska", dependencies=[Depends(inloggad)])
def granska(g: GranskaIn):
    """Granska ett schema från ett annat system mot reglerna."""
    fel = kontrollera_indata(g.indata)
    if fel:
        return JSONResponse({"fel": fel}, status_code=422)
    return validate.kontrollera(g.indata, g.schemadata)


@app.get("/api/exempel", dependencies=[Depends(inloggad)])
def exempel():
    ut = []
    for f in sorted(FALL.glob("*.json")) if FALL.is_dir() else []:
        d = json.loads(f.read_text(encoding="utf-8"))
        beskr = d.pop("beskrivning", "")
        d.pop("forvantat", None)
        ut.append({"namn": d.get("enhet") or f.stem, "beskrivning": beskr, "indata": d})
    return ut


# ---------------------------------------------------------------- konsekvensanalys
# Analyser finns bara i minnet: de är underlag för ett beslut, inte något som ska sparas.
ANALYSER = {}


class AnalysIn(BaseModel):
    budget: Optional[float] = None
    tid_per_steg_s: Optional[float] = None


def _kor_scenario(aid: str, i: int, tid_s: float):
    a = ANALYSER.get(aid)
    if not a:
        return
    s = a["scenarier"][i]
    s["status"] = "kör"
    try:
        res = los(forbered(copy.deepcopy(s["indata"])), tid_s, min(8, os.cpu_count() or 1), tyst=True)
        g = validate.kontrollera(copy.deepcopy(s["indata"]), res) if res["status"] == "OK" else None
        s.update(resultat=res, granskning=g, status="klar",
                 konsekvenser=analysmotor.konsekvenser(s["indata"], res, g, a["underlag"]["budget_timmar_vecka"]))
    except Exception as e:  # visas för användaren
        s.update(status="fel", fel=f"{type(e).__name__}: {e}")
    if all(x["status"] in ("klar", "fel") for x in a["scenarier"]):
        a["status"] = "klar"
        a["ordning"] = analysmotor.rangordna(a["scenarier"])


@app.post("/api/enheter/{eid}/analys", dependencies=[Depends(_behorig)], status_code=202)
def ny_analys(eid: int, inn: AnalysIn):
    e = db.enhet(eid)
    if not e:
        raise HTTPException(404, "Enheten finns inte.")
    indata = e["indata"]
    fel = kontrollera_indata(indata)
    if fel:
        return JSONResponse({"fel": fel}, status_code=422)
    try:
        f = analysmotor.forslag(indata, inn.budget)
    except IndataFel as ex:
        return JSONResponse({"fel": [str(ex)]}, status_code=422)
    aid = uuid.uuid4().hex[:10]
    for s in f["scenarier"]:
        s["status"] = "i kö"
        try:
            s["balans"] = rakna_balans(copy.deepcopy(s["indata"]))["forvantade_vakanser"]
        except Exception:
            s["balans"] = None
    ANALYSER[aid] = {"id": aid, "enhet_id": eid, "status": "kör", "underlag": f["underlag"], "scenarier": f["scenarier"],
                     "skapad": time.time()}
    while len(ANALYSER) > 20:  # håll minnet litet
        ANALYSER.pop(min(ANALYSER, key=lambda k: ANALYSER[k]["skapad"]))
    tid_s = max(2.0, min(MAX_TID, float(inn.tid_per_steg_s or 5)))
    for i in range(len(f["scenarier"])):
        korare.submit(_kor_scenario, aid, i, tid_s)
    return {"id": aid}


@app.get("/api/analys/{aid}", dependencies=[Depends(inloggad)])
def hamta_analys(aid: str, request: Request):
    a = ANALYSER.get(aid)
    if not a:
        raise HTTPException(404, "Analysen finns inte längre. Gör en ny.")
    _behorig(request, a["enhet_id"])
    return a


class AnvandIn(BaseModel):
    index: int


@app.post("/api/analys/{aid}/anvand", dependencies=[Depends(inloggad)], status_code=201)
def anvand_forslag(aid: str, inn: AnvandIn, request: Request):
    """Spara ett förslag som en ny enhet, med det lagda schemat som första körning."""
    a = ANALYSER.get(aid)
    if not a or not 0 <= inn.index < len(a["scenarier"]):
        raise HTTPException(404, "Förslaget finns inte längre.")
    _behorig(request, a["enhet_id"])
    s, e = a["scenarier"][inn.index], db.enhet(a["enhet_id"])
    namn = f"{e['namn'] if e else 'Enhet'} – {s['namn']}"
    indata = copy.deepcopy(s["indata"])
    indata["enhet"] = namn
    eid = db.skapa_enhet(namn, indata)
    if s.get("status") == "klar" and s.get("resultat"):
        kid = db.skapa_korning(eid, "Körning 1 (från analysen)", indata, None)
        db.uppdatera_korning(kid, status="klar", steg=None, resultat=s["resultat"], granskning=s.get("granskning"))
    return {"id": eid}


# ---------------------------------------------------------------- schemaassistent
# Webbläsaren kör verktygen (statisk/assistent.js) och skickar hela samtalet hit; servern lägger
# till nyckeln och anropar Claude. Ändringar som assistenten föreslår godkänns i gränssnittet.

class AssistentIn(BaseModel):
    system: str
    messages: list
    tools: list


@app.get("/api/assistent/status", dependencies=[Depends(inloggad)])
def assistent_status():
    from schemawebb import ai_core
    if ai_core.provider() != "anthropic":
        return {"tillganglig": ai_core.available()}
    return {"tillganglig": bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))}


@app.post("/api/assistent", dependencies=[Depends(inloggad)])
def assistent(a: AssistentIn):
    from schemawebb import ai_core, ai_control
    if not assistent_status()["tillganglig"]:
        return _assistent_anrop(a)
    provider = ai_core.provider()
    model = os.environ.get("DODEX_OPENAI_MODEL", "") if provider == "openai" else os.environ.get("SCHEMA_ASSISTENT_MODELL", "claude-opus-5-5")
    try:
        call_id = ai_control.reserve(provider, model)
    except ai_control.QuotaExceeded:
        raise HTTPException(429, "Dagens AI-kvot är förbrukad. Schemaplanering utan AI fungerar fortfarande.")
    except (ValueError, OSError):
        raise HTTPException(503, "AI-kvoten kunde inte kontrolleras.")
    start = time.monotonic()
    result = None
    try:
        result = _assistent_anrop(a)
        return result
    finally:
        ai_control.finish(call_id, result is not None, round((time.monotonic()-start)*1000),
                          result.get("ai_usage") if result else None)


@app.get("/api/ai-control", dependencies=[Depends(chef)])
def ai_control_status():
    from schemawebb import ai_core, ai_control
    return {**ai_control.summary(), "provider": ai_core.provider(),
            "configured": assistent_status()["tillganglig"]}


@app.get("/ai-control", dependencies=[Depends(chef)])
def ai_control_page():
    return FileResponse(STATISK / "ai-control.html")


def _assistent_anrop(a: AssistentIn):
    from schemawebb import ai_core
    if ai_core.provider() != "anthropic":
        if not ai_core.available():
            raise HTTPException(503, "Vald AI-leverantör är inte konfigurerad.")
        try:
            return ai_core.run_openai(a.system, a.messages, a.tools)
        except (ValueError, KeyError, TypeError):
            raise HTTPException(502, "AI-underlaget eller modellsvaret kunde inte behandlas.")
        except (OSError, TimeoutError):
            raise HTTPException(502, "AI-leverantören kunde inte nås eller svarade med fel.")
    if not assistent_status()["tillganglig"]:
        raise HTTPException(503, "Assistenten behöver en API-nyckel från Anthropic. Se docs/assistent.md.")
    import anthropic
    klient = anthropic.Anthropic()
    try:
        svar = klient.beta.messages.create(
            model=os.environ.get("SCHEMA_ASSISTENT_MODELL", "claude-opus-5-5"),
            max_tokens=16000,
            system=a.system,
            messages=a.messages,
            tools=a.tools,
            output_config={"effort": "medium"},
            cache_control={"type": "ephemeral"},
            # om en fråga nekas av säkerhetsfiltren tar en annan modell över i samma anrop
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        raise HTTPException(502, "API-nyckeln godkändes inte. Kontrollera ANTHROPIC_API_KEY.")
    except anthropic.PermissionDeniedError:
        raise HTTPException(502, "API-nyckeln saknar behörighet till modellen.")
    except anthropic.RateLimitError:
        raise HTTPException(429, "För många frågor just nu. Vänta en stund och försök igen.")
    except anthropic.BadRequestError as e:
        raise HTTPException(502, f"Claude kunde inte läsa frågan: {e.message}")
    except anthropic.APIStatusError as e:
        raise HTTPException(502, f"Claude svarade med fel {e.status_code}. Försök igen om en stund.")
    except anthropic.APIConnectionError:
        raise HTTPException(502, "Kunde inte nå Claude. Kontrollera internetanslutningen.")
    return {"content": [b.model_dump(mode="json", exclude_none=True) for b in svar.content],
            "stop_reason": svar.stop_reason,
            "ai_usage": {"provider": "anthropic",
                         "input_tokens": getattr(getattr(svar, "usage", None), "input_tokens", None),
                         "output_tokens": getattr(getattr(svar, "usage", None), "output_tokens", None)}}


# ---------------------------------------------------------------- Smart Repair (docs/smart-repair.md)
# Datumlagd omplanering från ett aktiverat grundschema. Grundschemat ändras aldrig; ett godkänt förslag sparas
# som faktisk planering i tabellen omplaneringar. Varje steg loggas i revisionsloggen.

class FranvaroIn(BaseModel):
    person: Optional[str] = Field(default=None, max_length=40)
    pass_id: Optional[str] = Field(default=None, max_length=120)
    fran: Optional[date] = None
    till: Optional[date] = None
    orsak: str = Field(default="sjuk", max_length=20)


class VakansIn(BaseModel):
    pass_id: Optional[str] = Field(default=None, max_length=120)
    person: Optional[str] = Field(default=None, max_length=40)


class BehovIn(BaseModel):
    datum: date
    dygnsdel: Literal["morgon", "kvall", "natt"]
    andring: int = Field(ge=-20, le=20)
    kompetens: Optional[str] = Field(default=None, max_length=40)
    start: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    slut: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")


class LasIn(BaseModel):
    pass_: list[str] = Field(default_factory=list, alias="pass", max_length=2000)
    dagar: list[date] = Field(default_factory=list, max_length=60)
    personer: list[str] = Field(default_factory=list, max_length=500)


class HandelserIn(BaseModel):
    franvaro: list[FranvaroIn] = Field(default_factory=list, max_length=500)
    vakanser: list[VakansIn] = Field(default_factory=list, max_length=500)
    behov: list[BehovIn] = Field(default_factory=list, max_length=500)
    las: LasIn = Field(default_factory=LasIn)


class VikarieIn(BaseModel):
    id: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    dygnsdelar: list[Literal["morgon", "kvall", "natt"]] = Field(default_factory=lambda: ["morgon", "kvall"])
    kompetenser: list[str] = Field(default_factory=list)
    max_pass: int = Field(default=5, ge=1, le=10)
    timkostnad_kr: Optional[float] = Field(default=None, gt=0, le=10000)


class RepairInst(BaseModel):
    timkostnad_kr: Optional[float] = Field(default=None, gt=0, le=10000)
    max_extra_minuter_vecka: Optional[int] = Field(default=None, ge=0, le=1200)
    max_extra_minuter_period: Optional[int] = Field(default=None, ge=0, le=4800)
    # längre referensperioder (ATL som standard; kollektivavtal kan avvika)
    max_extra_minuter_ar: Optional[int] = Field(default=None, ge=0, le=30000)
    berakningsperiod_manader: Optional[int] = Field(default=None, ge=1, le=12)
    max_snitt_minuter_vecka: Optional[int] = Field(default=None, ge=600, le=2880)
    # lokal regel om block minst 2 dagar: användaren kan tillåta enstaka extrapass, och det visas som avvikelse
    tillat_enstaka_pass: Optional[bool] = None
    ob: Optional[bool] = None
    # "akut" (korttidsfrånvaro) eller "period" (omplanering inför en period: ingen mertid/övertid, saldo)
    lage: Optional[Literal["akut", "period"]] = None
    saldo_minuter: Optional[int] = Field(default=None, ge=0, le=2400)
    saldo: Optional[dict[str, int]] = None  # ingående saldo i minuter per id-kod; annars förslag från förra perioden
    vikarier: list[VikarieIn] = Field(default_factory=list, max_length=30)


class RepairIn(BaseModel):
    fran: date
    till: date
    namn: Optional[str] = Field(default=None, max_length=120)
    handelser: HandelserIn = Field(default_factory=HandelserIn)
    installningar: RepairInst = Field(default_factory=RepairInst)
    profiler: list[Literal["stabilitet", "ekonomi", "kontinuitet", "balanserad"]] = Field(
        default_factory=lambda: ["stabilitet", "ekonomi", "kontinuitet", "balanserad"])
    vikter: Optional[dict[Literal["andringar", "kostnad", "kontinuitet"], int]] = None
    tid_per_steg_s: float = Field(default=2.0, ge=0.5, le=20)
    avvagning: bool = True


def _vem(s):
    return s["anvandare"] or ("gemensamt lösenord" if _kravs() else "lokalt")


def _handelser(h: HandelserIn):
    d = h.model_dump(mode="json", by_alias=True)
    d["franvaro"] = [{k: v for k, v in f.items() if v is not None} for f in d["franvaro"]]
    d["vakanser"] = [{k: v for k, v in f.items() if v is not None} for f in d["vakanser"]]
    d["behov"] = [{k: v for k, v in f.items() if v is not None} for f in d["behov"]]
    return d


def _godkanda_som_kontext(eid, fran, till, utom=None):
    """Godkända omplaneringar (faktisk planering) som gäller i horisonten, som kontext för en ny."""
    ut = []
    for o in db.godkanda_omplaneringar(eid, fran, till):
        if o["id"] == utom or not o.get("utfall"):
            continue
        vald = o.get("vald") or {}
        plan = omplanering.vald_plan(o["utfall"], vald)
        if plan is None:
            continue
        ut.append({"id": o["id"], "handelser": o["handelser"], "plan": plan, "meta": o["utfall"]["underlag"]["meta"],
                   "vikarier": (o.get("installningar") or {}).get("vikarier") or []})
    return ut


def _historik(eid, utom=None):
    """Alla godkända omplaneringar i enheten (faktisk planering), för arbetstid över längre perioder."""
    ut = []
    for o in db.godkanda_omplaneringar(eid, "0000-01-01", "9999-12-31"):
        if o["id"] == utom or not o.get("utfall"):
            continue
        plan = omplanering.vald_plan(o["utfall"], o.get("vald") or {})
        if plan is not None:
            ut.append({"id": o["id"], "plan": plan, "meta": o["utfall"]["underlag"]["meta"],
                       "lage": (o.get("installningar") or {}).get("lage") or "akut"})
    return ut


def _saldo_forslag(eid, fran, utom=None):
    """Utgående saldo per person från den senast godkända periodomplaneringen som slutar före `fran`."""
    bast = None
    for o in db.godkanda_omplaneringar(eid, "0000-01-01", "9999-12-31"):
        if o["id"] == utom or not o.get("utfall") or (o.get("installningar") or {}).get("lage") != "period":
            continue
        if o["till"] >= fran.isoformat() or (bast and o["till"] <= bast["till"]):
            continue
        bast = o
    if not bast:
        return {}
    r = omplanering.valt_alternativ(bast["utfall"], bast.get("vald") or {})
    saldo = ((r or {}).get("konsekvenser") or {}).get("saldo") or {}
    return {pid: x["utgaende"] for pid, x in saldo.items()}


def _externa(eid, indata, fran, till, manader):
    """Pass som enhetens medarbetare har i andra enheter, kopplade med samma anställnings-id (`anstallning`).

    Grundschemat och godkända omplaneringar i de andra enheterna. Ger {person: [pass]} med lokala tider.
    Bara tider: den andra enhetens namn och övriga uppgifter tas inte med (kontot kanske inte har behörighet dit).
    """
    koppling = {str(p["anstallning"]): p["id"] for p in indata.get("personal") or [] if p.get("anstallning")}
    if not koppling:
        return {}
    ut = defaultdict(list)
    h0, h1, perioder = omplanering.arbetstidsperioder(fran, till, manader)
    perioder = [(a, b) for typ, a, b in perioder if typ == "berakningsperiod"]
    start = min([h0 - timedelta(days=1), *(a for a, _ in perioder)])
    slut = max([h1, *(b for _, b in perioder)])
    for e in db.enheter():
        if e["id"] == eid:
            continue
        ind = (db.enhet(e["id"]) or {}).get("indata") or {}
        ihop = {p["id"]: koppling[str(p["anstallning"])] for p in ind.get("personal") or []
                if p.get("anstallning") and str(p["anstallning"]) in koppling}
        if not ihop:
            continue
        akt = db.aktiveringar(e["id"])
        if not akt:
            continue
        korningar = {a["korning_id"]: db.korning(a["korning_id"]) for a in akt}
        historik = _historik(e["id"])
        fran_dag = start
        while fran_dag < slut:
            till_dag = min(slut, fran_dag + timedelta(days=366))
            for x in omplanering.daterad_plan(akt, korningar, fran_dag, till_dag, historik):
                if x["person"] in ihop:
                    ut[ihop[x["person"]]].append({**x, "enhet": "annan enhet"})
            fran_dag = till_dag
    return dict(ut)


def _underlag(eid, fran, till, handelser, inst):
    e = db.enhet(eid)
    akt = db.aktiveringar(eid)
    if not akt:
        raise omplanering.Omplaneringsfel("Enheten har inget godkänt och aktiverat grundschema. Godkänn ett schema först.")
    korningar = {a["korning_id"]: db.korning(a["korning_id"]) for a in akt}
    fran_k = (fran - timedelta(days=21)).isoformat()
    till_k = (till + timedelta(days=21)).isoformat()
    godkanda = _godkanda_som_kontext(eid, fran_k, till_k)
    if till < fran or (till - fran).days >= omplanering.MAX_DAGAR:
        # Låt adaptern ge det ordinarie felmeddelandet före utökade datumläsningar.
        omplanering.bygg(e["indata"], akt, korningar, fran, till, handelser, inst)
    manader = inst.get("berakningsperiod_manader") or omplanering.STANDARD["berakningsperiod_manader"]
    u = omplanering.bygg(e["indata"], akt, korningar, fran, till, handelser, inst, godkanda=godkanda,
                         historik=_historik(eid), externa=_externa(eid, e["indata"], fran, till, manader),
                         saldo_forslag=_saldo_forslag(eid, fran) if (inst or {}).get("lage") == "period" else None)
    return u, [g["id"] for g in godkanda]


def _omplaneringsbas(o):
    u, godk = _underlag(o["enhet_id"], date.fromisoformat(o["fran"]), date.fromisoformat(o["till"]),
                         o["handelser"], o["installningar"])
    # Även fasta pass från andra enheter och längre arbetstidsperioder ingår i modellen.
    revision = hashlib.sha256(json.dumps([u, godk], sort_keys=True).encode()).hexdigest()
    return u, godk, revision


@app.get("/api/enheter/{eid}/smart-repair/grundscheman")
def smart_repair_grundscheman(eid: int, request: Request):
    _behorig(request, eid)
    return db.aktiveringar(eid)


def _kor_omplanering(oid: int, profiler, tid_s, vikter, avvagning):
    o = db.omplanering(oid)
    if o is None:
        return
    db.uppdatera_omplanering(oid, status="kör", steg="Bygger underlag")
    try:
        with db.omplaneringsunderlag():
            u, godk, revision = _omplaneringsbas(o)
        db.uppdatera_omplanering(oid, steg="Optimerar")
        utfall = omplanering.optimera(u, tuple(profiler), tid_s, vikter, avvagning)
        utfall["underlag"] = omplanering.vy(u)
        utfall["bas_godkanda"] = godk
        utfall["bas_revision"] = revision
        db.uppdatera_omplanering(oid, status="klar", steg=None, utfall=utfall)
        db.logga("omplanering_beraknad", enhet_id=o["enhet_id"], objekt=f"omplanering:{oid}",
                 detaljer={p: {"status": r.get("status"), "vakanser": len(r.get("vakanser") or [])}
                           for p, r in utfall["alternativ"].items()})
    except omplanering.Omplaneringsfel as e:
        db.uppdatera_omplanering(oid, status="fel", steg=None, fel=str(e))
    except Exception as e:  # visas för användaren
        db.uppdatera_omplanering(oid, status="fel", steg=None, fel=f"Oväntat fel: {type(e).__name__}: {e}")


@app.post("/api/enheter/{eid}/smart-repair/forhandsvisa")
def smart_repair_forhandsvisa(eid: int, r: RepairIn, request: Request):
    """Planen efter registrerade störningar, före omplaneringen. Räknar inget med lösaren och sparar inget."""
    _behorig(request, eid)
    try:
        u, godk = _underlag(eid, r.fran, r.till, _handelser(r.handelser), r.installningar.model_dump(mode="json"))
    except omplanering.Omplaneringsfel as e:
        return JSONResponse({"fel": [str(e)]}, status_code=422)
    f = omplanering.fore(u)
    return {"underlag": omplanering.vy(u), "fore": {"plan": f, "kapacitet": omplanering.kapacitet(u, f),
                                                      "konsekvenser": omplanering.konsekvenser(u, f, f)},
            "bas_godkanda": godk}


@app.post("/api/enheter/{eid}/smart-repair", status_code=202)
def smart_repair_ny(eid: int, r: RepairIn, request: Request):
    s = _behorig(request, eid)
    h, inst = _handelser(r.handelser), r.installningar.model_dump(mode="json")
    try:
        _underlag(eid, r.fran, r.till, h, inst)  # fel i underlaget visas direkt
    except omplanering.Omplaneringsfel as e:
        return JSONResponse({"fel": [str(e)]}, status_code=422)
    namn = (r.namn or "").strip() or f"Omplanering {r.fran.isoformat()}–{r.till.isoformat()}"
    oid = db.skapa_omplanering(eid, namn, r.fran.isoformat(), r.till.isoformat(), h, inst, _vem(s))
    db.logga("omplanering_skapad", _vem(s), s["roll"], eid, f"omplanering:{oid}",
             {"fran": r.fran.isoformat(), "till": r.till.isoformat(), "franvaro": len(h["franvaro"]),
              "vakanser": len(h["vakanser"]), "behov": len(h["behov"]),
              "las": {k: len(v) for k, v in h["las"].items()}, "profiler": r.profiler})
    tid_s = max(0.5, min(MAX_TID, r.tid_per_steg_s))
    omplanerare.submit(_kor_omplanering, oid, r.profiler, tid_s, r.vikter, r.avvagning)
    return {"id": oid}


@app.get("/api/enheter/{eid}/smart-repair")
def smart_repair_lista(eid: int, request: Request):
    _behorig(request, eid)
    return db.omplaneringar(eid)


def _omplanering(oid: int, request: Request):
    inloggad(request)
    o = db.omplanering(oid)
    if not o:
        raise HTTPException(404, "Omplaneringen finns inte.")
    s = _behorig(request, o["enhet_id"])
    return o, s


@app.get("/api/smart-repair/{oid}")
def smart_repair_hamta(oid: int, request: Request):
    o, _ = _omplanering(oid, request)
    return o


class BeslutIn(BaseModel):
    beslut: Literal["godkand", "forkastad"]
    profil: Optional[Literal["stabilitet", "ekonomi", "kontinuitet", "balanserad"]] = None
    punkt: Optional[int] = Field(default=None, ge=0, le=50)
    kommentar: Optional[str] = Field(default=None, max_length=500)


@app.post("/api/smart-repair/{oid}/beslut")
def smart_repair_beslut(oid: int, b: BeslutIn, request: Request):
    """Godkänn ett alternativ som faktisk planering, eller förkasta. Grundschemat ändras inte."""
    with db.omplaneringsunderlag(skriv=True) as conn:
        o, s = _omplanering(oid, request)
        if b.beslut == "godkand" and not _far_godkanna(s):
            raise HTTPException(403, "Bara en chef kan godkänna här. Logga in med ett chefskonto.")
        if o["status"] != "klar":
            raise HTTPException(409, "Omplaneringen är inte färdigberäknad.")
        if o.get("beslut"):
            raise HTTPException(409, "Det finns redan ett beslut för omplaneringen.")
        vald = None
        if b.beslut == "godkand":
            vald = {"profil": b.profil, "punkt": b.punkt}
            if (b.profil is None) == (b.punkt is None):
                raise HTTPException(422, "Välj antingen en profil eller en punkt på avvägningskurvan.")
            r = omplanering.valt_alternativ(o["utfall"], vald)
            if r is None:
                raise HTTPException(404, "Alternativet finns inte.")
            if r.get("status") not in ("OPTIMAL", "FEASIBLE", None) or r.get("fel") or r.get("regelkontroll"):
                raise HTTPException(409, "Alternativet bryter mot en hård regel och kan inte godkännas.")
            try:
                _, _, revision = _omplaneringsbas(o)
            except omplanering.Omplaneringsfel:
                revision = None
            if revision is None or revision != o["utfall"].get("bas_revision"):
                raise HTTPException(409, "Planeringsunderlaget har ändrats eller behöver uppdateras. Gör en ny beräkning.")
        db.spara_omplaneringsbeslut(conn, oid, o["enhet_id"], b.beslut, vald, _vem(s), s["roll"],
                                   (b.kommentar or "").strip() or None)
        return db.omplanering(oid)


@app.get("/api/smart-repair/{oid}/excel")
def smart_repair_excel(oid: int, request: Request, profil: Optional[str] = None, punkt: Optional[int] = None):
    o, s = _omplanering(oid, request)
    if o["status"] != "klar":
        raise HTTPException(409, "Omplaneringen är inte färdigberäknad.")
    vald = {"profil": profil, "punkt": punkt} if (profil or punkt is not None) else (o.get("vald") or {"profil": "stabilitet"})
    if omplanering.valt_alternativ(o["utfall"], vald) is None:
        raise HTTPException(404, "Alternativet finns inte.")
    db.logga("omplanering_export", _vem(s), s["roll"], o["enhet_id"], f"omplanering:{oid}", {"vald": vald, "format": "xlsx"})
    namn = "".join(c if c.isalnum() or c in "-_" else "_" for c in o["namn"])
    return Response(export.smart_repair_excel(o, vald), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{namn}_{oid}.xlsx"'})


@app.get("/api/smart-repair/{oid}/holly")
def smart_repair_holly(oid: int, request: Request):
    """Strukturerat underlag för Holly (docs/smart-repair.md). Inga namn; förklarar, ändrar inget."""
    o, _ = _omplanering(oid, request)
    if o["status"] != "klar":
        raise HTTPException(409, "Omplaneringen är inte färdigberäknad.")
    return omplanering.holly_kontext_lagrad(o)


@app.get("/api/enheter/{eid}/revisionslogg")
def revisionslogg(eid: int, request: Request):
    _behorig(request, eid)
    return db.revisionslogg(eid)


class EnheterIn(BaseModel):
    enheter: list[int] = Field(default_factory=list, max_length=500)


@app.get("/api/anvandare/{namn}/enheter")
def hamta_kontots_enheter(namn: str, request: Request):
    chef(request)
    return {"enheter": db.anvandarens_enheter(namn)}


@app.put("/api/anvandare/{namn}/enheter")
def satt_kontots_enheter(namn: str, e: EnheterIn, request: Request):
    """Enhetsavgränsning: tom lista betyder alla enheter."""
    s = chef(request)
    if not db.anvandare(namn):
        raise HTTPException(404, "Kontot finns inte.")
    db.satt_anvandarens_enheter(namn, e.enheter)
    db.logga("behorighet_andrad", _vem(s), s["roll"], None, f"konto:{namn}", {"enheter": sorted(set(e.enheter))})
    return {"enheter": db.anvandarens_enheter(namn)}


@app.get("/halsa")
def halsa():
    return {"ok": True}


@app.get("/")
def startsida():
    return FileResponse(STATISK / "index.html")


app.mount("/statisk", StaticFiles(directory=STATISK), name="statisk")
