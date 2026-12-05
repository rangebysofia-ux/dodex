"""Lagring i SQLite: enheter (indata) och körningar (resultat).

Filen ligger i katalogen som anges med miljövariabeln SCHEMA_DATA (standard ./data).
"""
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

_las = threading.RLock()
_conn = None

SCHEMA = """
create table if not exists enheter (
    id integer primary key autoincrement,
    namn text not null,
    indata text not null,
    skapad real not null,
    andrad real not null
);
create table if not exists korningar (
    id integer primary key autoincrement,
    enhet_id integer references enheter(id) on delete cascade,
    namn text not null,
    status text not null,
    steg text,
    indata text not null,
    resultat text,
    granskning text,
    forklaring text,
    balans text,
    fel text,
    skapad real not null,
    sekunder real
);
create index if not exists korningar_enhet on korningar(enhet_id);
-- konton med roller: chef (får godkänna och aktivera scheman, hanterar konton) eller schemaläggare
create table if not exists anvandare (
    id integer primary key autoincrement,
    namn text not null unique collate nocase,
    losenord text not null,
    roll text not null check (roll in ('chef', 'schemalaggare')),
    skapad real not null
);
-- godkända och aktiverade grundscheman: körningen är låst och gäller för enheten från datumet
create table if not exists aktiveringar (
    id integer primary key autoincrement,
    enhet_id integer not null references enheter(id) on delete cascade,
    korning_id integer not null unique references korningar(id) on delete cascade,  -- appen hindrar att ett godkänt schema tas bort
    fran_datum text not null,
    godkand_av text not null,
    godkand_tid real not null
);
create index if not exists aktiveringar_enhet on aktiveringar(enhet_id);
-- Smart Repair: datumlagda omplaneringar. Separat från grundschemat (korningar/aktiveringar), som aldrig ändras.
create table if not exists omplaneringar (
    id integer primary key autoincrement,
    enhet_id integer not null references enheter(id) on delete cascade,
    namn text not null,
    fran text not null,
    till text not null,
    handelser text not null,
    installningar text not null,
    status text not null,
    steg text,
    utfall text,
    fel text,
    beslut text check (beslut in ('godkand', 'forkastad')),
    vald text,
    beslutad_av text,
    beslutad_tid real,
    kommentar text,
    skapad_av text,
    skapad real not null
);
create index if not exists omplaneringar_enhet on omplaneringar(enhet_id);
-- revisionslogg: bara tillägg, ingen funktion tar bort eller ändrar rader
create table if not exists revisionslogg (
    id integer primary key autoincrement,
    tid real not null,
    anvandare text,
    roll text,
    enhet_id integer,
    handelse text not null,
    objekt text,
    detaljer text
);
create index if not exists revisionslogg_enhet on revisionslogg(enhet_id);
-- enhetsavgränsning: har ett konto rader här når det bara de enheterna (chefer når alla)
create table if not exists anvandare_enheter (
    namn text not null collate nocase,
    enhet_id integer not null,
    primary key (namn, enhet_id)
);
-- inställningar för hela tjänsten, till exempel organisationsstrukturen (JSON)
create table if not exists installningar (
    nyckel text primary key,
    varde text not null
);
"""

JSONFALT = ("indata", "resultat", "granskning", "forklaring", "balans")


def sokvag():
    return Path(os.environ.get("SCHEMA_DATA", "data")) / "schemasystem.db"


def anslut(fil=None):
    global _conn
    with _las:
        if _conn is not None:
            _conn.close()
        fil = Path(fil) if fil else sokvag()
        fil.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(fil, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("pragma foreign_keys = on")
        _conn.execute("pragma journal_mode = wal")
        _conn.executescript(SCHEMA)
        # enheten placeras i organisationsstrukturen (kolumnen läggs till i äldre databaser)
        kolumner = [r[1] for r in _conn.execute("pragma table_info(enheter)")]
        if "org" not in kolumner:
            _conn.execute("alter table enheter add column org text")
        if "farg" not in kolumner:  # enhetens egen färg; saknas den gäller verksamhetens
            _conn.execute("alter table enheter add column farg text")
        # körningar som var igång när servern stängdes blir aldrig klara
        _conn.execute("update korningar set status = 'fel', fel = 'Avbröts när servern startades om. Kör igen.' "
                      "where status in ('i kö', 'kör')")
        _conn.execute("update omplaneringar set status = 'fel', steg = null, fel = 'Avbröts när servern startades om. Kör igen.' "
                      "where status in ('i kö', 'kör')")
        _conn.commit()


def _db():
    if _conn is None:
        anslut()
    return _conn


def _rad(r, falt=JSONFALT):
    if r is None:
        return None
    d = dict(r)
    for k in falt:
        if k in d and d[k] is not None:
            d[k] = json.loads(d[k])
    return d


def kor(sql, *args):
    with _las:
        c = _db().execute(sql, args)
        _db().commit()
        return c


def hamta(sql, *args):
    with _las:
        return [_rad(r) for r in _db().execute(sql, args).fetchall()]


# ---------------------------------------------------------------- enheter

def enheter():
    with _las:
        rader = _db().execute(
            "select e.id, e.namn, e.andrad, e.org, e.farg, json_array_length(json_extract(e.indata, '$.personal')) as personer, "
            "json_extract(e.indata, '$.team') as team, "
            "(select count(*) from korningar k where k.enhet_id = e.id) as korningar "
            "from enheter e order by e.andrad desc").fetchall()
    ut = []
    for r in rader:
        e = dict(r)
        # områden/team för organisationsstödet: bara id, namn och färg
        e["team"] = [{k: t.get(k) for k in ("id", "namn", "farg")} for t in json.loads(e["team"] or "[]") if isinstance(t, dict)]
        ut.append(e)
    return ut


def enhet(eid):
    r = hamta("select * from enheter where id = ?", eid)
    return r[0] if r else None


def skapa_enhet(namn, indata, org=None, farg=None):
    nu = time.time()
    return kor("insert into enheter (namn, indata, skapad, andrad, org, farg) values (?, ?, ?, ?, ?, ?)",
               namn, json.dumps(indata, ensure_ascii=False), nu, nu, org or None, farg or None).lastrowid


def spara_enhet(eid, namn, indata, org=...):
    """org=... behåller placeringen; None eller "" tar bort den."""
    if org is ...:
        return kor("update enheter set namn = ?, indata = ?, andrad = ? where id = ?",
                   namn, json.dumps(indata, ensure_ascii=False), time.time(), eid).rowcount
    return kor("update enheter set namn = ?, indata = ?, andrad = ?, org = ? where id = ?",
               namn, json.dumps(indata, ensure_ascii=False), time.time(), org or None, eid).rowcount


def flytta_enhet(eid, org):
    return kor("update enheter set org = ? where id = ?", org or None, eid).rowcount


def farga_enhet(eid, farg):
    return kor("update enheter set farg = ? where id = ?", farg or None, eid).rowcount


def flytta_alla(fran, till):
    return kor("update enheter set org = ? where org = ?", till or None, fran).rowcount


def installning(nyckel, standard=None):
    with _las:
        r = _db().execute("select varde from installningar where nyckel = ?", (nyckel,)).fetchone()
    return json.loads(r[0]) if r else standard


def satt_installning(nyckel, varde):
    kor("insert into installningar (nyckel, varde) values (?, ?) on conflict(nyckel) do update set varde = excluded.varde",
        nyckel, json.dumps(varde, ensure_ascii=False))


def ta_bort_enhet(eid):
    return kor("delete from enheter where id = ?", eid).rowcount


# ---------------------------------------------------------------- körningar

def skapa_korning(enhet_id, namn, indata, balans=None):
    return kor("insert into korningar (enhet_id, namn, status, steg, indata, balans, skapad) "
               "values (?, ?, 'i kö', 'Väntar på tur', ?, ?, ?)",
               enhet_id, namn, json.dumps(indata, ensure_ascii=False),
               json.dumps(balans, ensure_ascii=False) if balans is not None else None, time.time()).lastrowid


def uppdatera_korning(kid, **falt):
    if not falt:
        return
    satt = ", ".join(f"{k} = ?" for k in falt)
    varden = [json.dumps(v, ensure_ascii=False) if k in JSONFALT and v is not None else v for k, v in falt.items()]
    kor(f"update korningar set {satt} where id = ?", *varden, kid)


def korningens_enhet(kid):
    with _las:
        rad = _db().execute("select enhet_id from korningar where id = ?", (kid,)).fetchone()
    return rad["enhet_id"] if rad else None


def korning(kid):
    r = hamta("select * from korningar where id = ?", kid)
    return r[0] if r else None


def korningar(enhet_id):
    """Lista utan de stora fälten, men med nyckeltal."""
    with _las:
        rader = _db().execute(
            "select id, enhet_id, namn, status, steg, fel, skapad, sekunder, "
            "json_extract(resultat, '$.status') as losning, json_extract(resultat, '$.kpi') as kpi, "
            "json_array_length(json_extract(granskning, '$.brott')) as brott, "
            "(select a.fran_datum from aktiveringar a where a.korning_id = korningar.id) as godkand_fran "
            "from korningar where enhet_id = ? order by id desc", (enhet_id,)).fetchall()
    ut = []
    for r in rader:
        d = dict(r)
        d["kpi"] = json.loads(d["kpi"]) if d["kpi"] else None
        ut.append(d)
    return ut


def ta_bort_korning(kid):
    return kor("delete from korningar where id = ?", kid).rowcount


# ---------------------------------------------------------------- konton

def anvandare_lista():
    with _las:
        return [dict(r) for r in _db().execute("select id, namn, roll, skapad from anvandare order by namn").fetchall()]


def anvandare(namn):
    with _las:
        r = _db().execute("select * from anvandare where namn = ?", (namn,)).fetchone()
    return dict(r) if r else None


def antal_anvandare(roll=None):
    with _las:
        if roll:
            return _db().execute("select count(*) from anvandare where roll = ?", (roll,)).fetchone()[0]
        return _db().execute("select count(*) from anvandare").fetchone()[0]


def skapa_anvandare(namn, losenord_hash, roll):
    return kor("insert into anvandare (namn, losenord, roll, skapad) values (?, ?, ?, ?)",
               namn, losenord_hash, roll, time.time()).lastrowid


def byt_losenord(namn, losenord_hash):
    return kor("update anvandare set losenord = ? where namn = ?", losenord_hash, namn).rowcount


def ta_bort_anvandare(namn):
    kor("delete from anvandare_enheter where namn = ?", namn)
    return kor("delete from anvandare where namn = ?", namn).rowcount


# ---------------------------------------------------------------- godkända scheman

def aktivera(enhet_id, korning_id, fran_datum, godkand_av):
    return kor("insert into aktiveringar (enhet_id, korning_id, fran_datum, godkand_av, godkand_tid) values (?, ?, ?, ?, ?)",
               enhet_id, korning_id, fran_datum, godkand_av, time.time()).lastrowid


def aktiveringar(enhet_id):
    """Alla godkända scheman för enheten, nyast först (efter datum de gäller från)."""
    with _las:
        rader = _db().execute(
            "select a.*, k.namn as korning_namn, json_extract(k.resultat, '$.veckor') as veckor "
            "from aktiveringar a join korningar k on k.id = a.korning_id "
            "where a.enhet_id = ? order by a.fran_datum desc, a.id desc", (enhet_id,)).fetchall()
    return [dict(r) for r in rader]


def aktivering_for(korning_id):
    with _las:
        r = _db().execute("select * from aktiveringar where korning_id = ?", (korning_id,)).fetchone()
    return dict(r) if r else None



# ---------------------------------------------------------------- Smart Repair (faktisk planering)

OMPL_JSON = ("handelser", "installningar", "utfall", "vald")


def _ompl(r):
    if r is None:
        return None
    d = dict(r)
    for k in OMPL_JSON:
        if d.get(k) is not None:
            d[k] = json.loads(d[k])
    return d


def skapa_omplanering(enhet_id, namn, fran, till, handelser, installningar, skapad_av):
    return kor("insert into omplaneringar (enhet_id, namn, fran, till, handelser, installningar, status, steg, skapad_av, skapad) "
               "values (?, ?, ?, ?, ?, ?, 'i kö', 'Väntar på tur', ?, ?)", enhet_id, namn, fran, till,
               json.dumps(handelser, ensure_ascii=False), json.dumps(installningar, ensure_ascii=False), skapad_av,
               time.time()).lastrowid


def uppdatera_omplanering(oid, **falt):
    if not falt:
        return
    satt = ", ".join(f"{k} = ?" for k in falt)
    varden = [json.dumps(v, ensure_ascii=False) if k in OMPL_JSON and v is not None else v for k, v in falt.items()]
    kor(f"update omplaneringar set {satt} where id = ?", *varden, oid)


def omplanering(oid):
    with _las:
        return _ompl(_db().execute("select * from omplaneringar where id = ?", (oid,)).fetchone())


def omplaneringar(enhet_id):
    with _las:
        rader = _db().execute(
            "select id, enhet_id, namn, fran, till, status, steg, fel, beslut, vald, beslutad_av, beslutad_tid, skapad_av, skapad "
            "from omplaneringar where enhet_id = ? order by id desc", (enhet_id,)).fetchall()
    return [_ompl(r) for r in rader]


def godkanda_omplaneringar(enhet_id, fran, till):
    """Godkända omplaneringar som överlappar [fran, till], äldst beslut först (faktisk planering)."""
    with _las:
        rader = _db().execute(
            "select * from omplaneringar where enhet_id = ? and beslut = 'godkand' and fran <= ? and till >= ? "
            "order by beslutad_tid, id", (enhet_id, till, fran)).fetchall()
    return [_ompl(r) for r in rader]


def logga(handelse, anvandare=None, roll=None, enhet_id=None, objekt=None, detaljer=None):
    kor("insert into revisionslogg (tid, anvandare, roll, enhet_id, handelse, objekt, detaljer) values (?, ?, ?, ?, ?, ?, ?)",
        time.time(), anvandare, roll, enhet_id, handelse, objekt,
        json.dumps(detaljer, ensure_ascii=False) if detaljer is not None else None)


@contextmanager
def omplaneringsunderlag(skriv=False):
    """Håll en sammanhängande ögonblicksbild medan underlaget läses."""
    with _las:
        conn = _db()
        conn.execute("begin immediate" if skriv else "begin")
        with conn:
            yield conn


def spara_omplaneringsbeslut(conn, oid, eid, beslut, vald, vem, roll, kommentar):
    tid = time.time()
    conn.execute(
        "update omplaneringar set beslut = ?, vald = ?, beslutad_av = ?, beslutad_tid = ?, kommentar = ? where id = ?",
        (beslut, json.dumps(vald) if vald else None, vem, tid, kommentar, oid),
    )
    conn.execute(
        "insert into revisionslogg (tid, anvandare, roll, enhet_id, handelse, objekt, detaljer) "
        "values (?, ?, ?, ?, ?, ?, ?)",
        (tid, vem, roll, eid, f"omplanering_{beslut}", f"omplanering:{oid}",
         json.dumps({"vald": vald, "kommentar": kommentar}, ensure_ascii=False)),
    )


def revisionslogg(enhet_id, antal=200):
    with _las:
        rader = _db().execute("select * from revisionslogg where enhet_id = ? order by id desc limit ?", (enhet_id, antal)).fetchall()
    ut = []
    for r in rader:
        d = dict(r)
        d["detaljer"] = json.loads(d["detaljer"]) if d["detaljer"] else None
        ut.append(d)
    return ut


def anvandarens_enheter(namn):
    with _las:
        return [r[0] for r in _db().execute("select enhet_id from anvandare_enheter where namn = ?", (namn,)).fetchall()]


def satt_anvandarens_enheter(namn, enheter):
    with _las:
        _db().execute("delete from anvandare_enheter where namn = ?", (namn,))
        _db().executemany("insert into anvandare_enheter (namn, enhet_id) values (?, ?)", [(namn, int(e)) for e in set(enheter)])
        _db().commit()
