"""Smart Repair: datumlagd omplanering av fasta pass (MPP).

Ingen skrivning till grundschema, databas eller lönesystem. Minuter på en absolut
tidslinje; anroparen ansvarar för konvertering och fullständig kontext (se
`schemamotor/omplanering.py`, som bygger indata från ett aktiverat grundschema).

Hårda regler är villkor i modellen och viktas aldrig: tillgänglighet, frånvaro,
verifierad kandidatlista, låsta pass, minst 11 h mellan pass, sammanhängande vila
i dygns- och veckovilofönster samt arbetstidsgränser. Behovet (vakanser) är
högsta mjuka nivå, därefter kompetenskrav, därefter profilens mål.
"""
from collections import defaultdict, namedtuple
import statistics
import time

from ortools.sat.python import cp_model

PROFILER = {
    "stabilitet": ("andringar", "kostnad", "kontinuitet"),
    "ekonomi": ("kostnad", "andringar", "kontinuitet"),
    "kontinuitet": ("kontinuitet", "andringar", "kostnad"),
    # viktad summa av normerade mål, sedan förändringar som avgörande
    "balanserad": ("balans", "andringar", "kostnad"),
}
PROFILTEXT = {
    "stabilitet": "Så få ändrade pass som möjligt",
    "ekonomi": "Lägsta merkostnad",
    "kontinuitet": "Ordinarie personal och samma ansikten",
    "balanserad": "Avvägning mellan stabilitet, ekonomi och kontinuitet",
}
STANDARDVIKTER = {"andringar": 2, "kostnad": 1, "kontinuitet": 1}
DYGNSVILA = 660


Arbetare = namedtuple("Arbetare", "tillganglig franvaro fonster max granser planerat taxa fasta dagregler grupper dagar golv")
Pass = namedtuple("Pass", "start slut arbete grund last kandidater vikt valfri dag dygnsdel")
DAGREGLER = {"BLOCK_MAX": "arbetsdagar i följd", "NATT_I_RAD": "nätter i rad", "KVALL_I_RAD": "kvällar i rad"}


def _integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name}: heltal >= {minimum} krävs")
    return value


def _interval(pair):
    if len(pair) != 2 or any(type(x) is not int for x in pair) or pair[0] >= pair[1]:
        raise ValueError("Ogiltigt tidsintervall")
    return tuple(pair)


def _overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]


def _prepare(data):
    horizon = _interval(data["horisont"])
    dagar = -(-(horizon[1] - horizon[0]) // 1440)
    workers, shifts = {}, {}
    for p in data["personal"]:
        pid = p["id"]
        if not isinstance(pid, str) or not pid or pid in workers:
            raise ValueError("Unikt person-id krävs")
        available = [_interval(x) for x in p["tillganglig"]]
        absent = [_interval(x) for x in p.get("franvaro", [])]
        windows = []
        for w in p["vilofonster"]:
            a, b = _interval((w["start"], w["slut"]))
            rest = _integer(w["minuter"], "vila", DYGNSVILA)
            if not (horizon[0] <= a < b <= horizon[1]) or b - a < rest:
                raise ValueError("Vilofönster måste ligga inom horisonten och rymma vilan")
            windows.append((a, b, rest))
        # Fönster kommer från verksamhetens redan beslutade dygns- och veckobryt.
        if not any(w[2] >= 2160 for w in windows) or not any(w[2] == DYGNSVILA for w in windows):
            raise ValueError("Både dygns- och veckovilofönster krävs per person")
        limits = [(*_interval((g["start"], g["slut"])), _integer(g["max_minuter"], "max_minuter"))
                  for g in p.get("arbetstidsgranser", [])]
        # lägsta arbetstid i ett intervall (periodomplanering: saldot mellan perioder får inte gå under gränsen)
        golv = [(*_interval((g["start"], g["slut"])), _integer(g["min_minuter"], "min_minuter"))
                for g in p.get("arbetstidsgolv", [])]
        # pass som personen redan har i andra enheter: fasta, flyttas inte, men räknas i vila och arbetstid
        fasta = []
        for i, f in enumerate(p.get("fasta_pass", [])):
            a, b = _interval((f["start"], f["slut"]))
            if not (horizon[0] <= a < b <= horizon[1]):
                raise ValueError("Fast pass utanför horisont")
            fid = f"extern:{pid}:{f.get('id', i)}"
            fasta.append((fid, Pass(a, b, _integer(f["arbetsminuter"], "arbetsminuter"), pid, True, {}, 1, False,
                                    _integer(f.get("dag", (a - horizon[0]) // 1440), "dag"), f.get("dygnsdel"))))
        regler = []
        for r in p.get("dagregler", []):
            if r["regel"] in DAGREGLER:
                regler.append((r["regel"], _integer(r["max_i_rad"], "max_i_rad", 1), r.get("dygnsdel")))
            elif r["regel"] == "BLOCK_MIN":
                regler.append(("BLOCK_MIN", 0, None))
            else:
                raise ValueError(f"Okänd dagregel {r['regel']}")
        workers[pid] = Arbetare(available, absent, windows,
                                _integer(p["max_arbetsminuter"], "max_arbetsminuter"), limits,
                                _integer(p.get("planerade_minuter", 0), "planerade_minuter"),
                                _integer(p.get("merkostnad_ore_per_minut", 0), "merkostnad_ore_per_minut"),
                                fasta, regler, [], dagar, golv)
    for s in data["pass"]:
        sid = s["id"]
        if not isinstance(sid, str) or not sid or sid in shifts or sid.startswith("extern:"):
            raise ValueError("Unikt pass-id krävs")
        a, b = _interval((s["start"], s["slut"]))
        if not (horizon[0] <= a < b <= horizon[1]):
            raise ValueError("Pass utanför horisont")
        work = _integer(s["arbetsminuter"], "arbetsminuter", 1)
        if work > b-a:
            raise ValueError("Arbetsminuter överstiger passets längd")
        old = s.get("grund")
        if old is not None and old not in workers:
            raise ValueError("Okänd person i grund")
        if s.get("last") and old is None:
            raise ValueError("Låst pass måste ha person")
        candidates = {}
        for c in s["kandidater"]:
            pid = c["person"]
            if pid not in workers or pid in candidates:
                raise ValueError("Okänd eller upprepad kandidat")
            # Kandidatlistan måste ha verifierats för kompetens, behörighet,
            # individuella begränsningar och enhetsrättigheter före anropet.
            cost = _integer(c["kostnad_ore"], "kostnad_ore")
            continuity = _integer(c["kontinuitetspoang"], "kontinuitetspoang")
            candidates[pid] = (cost, continuity)
        shifts[sid] = Pass(a, b, work, old, bool(s.get("last")), candidates,
                           _integer(s.get("andringsvikt", 1), "andringsvikt", 1), bool(s.get("valfri")),
                           _integer(s.get("dag", (a - horizon[0]) // 1440), "dag"), s.get("dygnsdel"))
    # passgrupper (lokala regler, t.ex. lediga helger): högst `max` av passen för personen
    for g in data.get("grupper", []):
        pid = g["person"]
        if pid not in workers or any(x not in shifts for x in g["pass"]):
            raise ValueError(f"Grupp {g.get('id')}: okänd person eller pass")
        workers[pid].grupper.append((g.get("id", ""), frozenset(g["pass"]), _integer(g["max"], "max"),
                                     g.get("regel", "HELG"), g.get("text", "lokal regel")))
    return workers, shifts


def _krav(data, shifts, workers):
    ut = []
    for k in data.get("kompetenskrav", []):
        if any(s not in shifts for s in k["pass"]) or any(p not in workers for p in k["personer"]):
            raise ValueError(f"Kompetenskrav {k.get('id')}: okänt pass eller person")
        ut.append((k.get("id", ""), list(k["pass"]), set(k["personer"]), _integer(k["minst"], "minst")))
    return ut


def _allowed(p, s):
    available, absent = p[0], p[1]
    a, b = s[:2]
    return (any(x <= a and b <= y for x, y in available)
            and not any(_overlap((a, b), t) for t in absent))


def _vila_finns(a, b, minimum, intervall):
    cursor, longest = a, 0
    for s, e in sorted(intervall):
        if s >= b or e <= a:
            continue
        longest = max(longest, max(a, s) - cursor)
        cursor = max(cursor, min(b, e))
    return max(longest, b - cursor) >= minimum


def _dagar_i_rad(dagar, k):
    """Fönster med k+1 dagar i följd: [(första dag, längd på hela följden)] en gång per följd."""
    ut, d = [], None
    for x in sorted(dagar):
        if d is None or x != d[1] + 1:
            d = [x, x]
            ut.append(d)
        else:
            d[1] = x
    return [(a, b - a + 1) for a, b in ut if b - a + 1 > k]


def _personfel(pid, worker, duties):
    """Hårda regler för en persons pass: lista med (kod, text, referens).

    `duties` är [(pass-id, Pass)], inklusive personens fasta pass. Brott som redan finns bland
    låsta och fasta pass (de kan inte ändras här) räknas inte som brott av omplaneringen.
    """
    windows, maximum, limits = worker.fonster, worker.max, worker.granser
    fel = []
    duties = sorted(duties, key=lambda d: d[1][0])
    konst = [(sid, s) for sid, s in duties if s.last]
    total = sum(s[2] for _, s in duties)
    if total > max(maximum, sum(s[2] for _, s in konst)):
        fel.append(("ARBETSTID", f"{total/60:g} h arbete, högst {maximum/60:g} h i perioden", None))
    for a, b, m in limits:
        summa = sum(s[2] for _, s in duties if a <= s[0] < b)
        if summa > max(m, sum(s[2] for _, s in konst if a <= s[0] < b)):
            fel.append(("ARBETSTID", f"{summa/60:g} h mellan {a} och {b}, högst {m/60:g} h", (a, b)))
    for a, b, m in worker.golv:
        summa = sum(s[2] for _, s in duties if a <= s[0] < b)
        if summa < m:
            fel.append(("ARBETSTID", f"{summa/60:g} h mellan {a} och {b}, minst {m/60:g} h", (a, b)))
    for (sa, a), (sb, b) in zip(duties, duties[1:]):
        if a.last and b.last:
            continue
        if b[0] < a[1]:
            fel.append(("OVERLAPP", "passen överlappar", (sa, sb)))
        elif b[0] - a[1] < DYGNSVILA:
            fel.append(("DYGNSVILA", f"bara {(b[0]-a[1])/60:.1f} h vila mellan passen (minst 11 h)", (sa, sb)))
    # par som inte ligger intill varandra men ändå överlappar (långa fasta pass)
    for i, (sa, a) in enumerate(duties):
        for sb, b in duties[i+2:]:
            if b[0] >= a[1]:
                break
            if not (a.last and b.last):
                fel.append(("OVERLAPP", "passen överlappar", (sa, sb)))
    for a, b, minimum in windows:
        if _vila_finns(a, b, minimum, [(s[0], s[1]) for _, s in duties]):
            continue
        if not _vila_finns(a, b, minimum, [(s[0], s[1]) for _, s in konst]):
            continue  # redan brott bland låsta och fasta pass
        kod = "VECKOVILA" if minimum >= 2160 else "DYGNSVILA"
        fel.append((kod, f"ingen sammanhängande vila på {minimum/60:g} h i fönstret", (a, b)))
    for gid, sids, mx, regel, text in worker.grupper:
        n = sum(1 for sid, _ in duties if sid in sids)
        if n > max(mx, sum(1 for sid, s in konst if sid in sids)):
            fel.append((regel, text, gid))
    for regel, k, dygnsdel in worker.dagregler:
        if regel == "BLOCK_MIN":
            arbetar = {s.dag for _, s in duties}
            for sid, s in duties:
                if s.grund != pid and not s.last and 0 < s.dag < worker.dagar - 1 \
                        and s.dag - 1 not in arbetar and s.dag + 1 not in arbetar:
                    fel.append(("BLOCK_MIN", "enstaka arbetsdag (block minst 2 dagar, lokal regel)", sid))
            continue
        dagar = {s.dag for _, s in duties if dygnsdel is None or s.dygnsdel == dygnsdel}
        kdagar = {s.dag for _, s in konst if dygnsdel is None or s.dygnsdel == dygnsdel}
        for d0, langd in _dagar_i_rad(dagar, k):
            # brott om något fönster med k+1 dagar i följden inte bara består av fasta/låsta dagar
            if any(len({d0 + j + i for i in range(k + 1)} - kdagar) for j in range(langd - k)):
                fel.append((regel, f"{langd} {DAGREGLER[regel]} (högst {k}, lokal regel)", d0))
    return fel


def _alla_pass(worker, duties):
    return list(duties) + list(worker.fasta)


def kontrollera(data, assignment):
    """Oberoende kontroll av ett resultat inom det uttryckliga delproblemet."""
    workers, shifts = _prepare(data)
    errors = []
    per = defaultdict(list)
    if set(assignment) != set(shifts):
        return ["Fel passmängd"]
    for sid, pid in assignment.items():
        s = shifts[sid]
        if s[4] and pid != s[3]:
            errors.append(f"{sid}: låst pass ändrat")
        if pid is None:
            continue
        if pid not in s[5] or not _allowed(workers[pid], s):
            errors.append(f"{sid}: otillåten kandidat")
            continue
        per[pid].append((sid, s))
    for pid, worker in workers.items():
        for kod, text, ref in _personfel(pid, worker, _alla_pass(worker, per[pid])):
            if kod == "ARBETSTID":
                errors.append(f"{pid}: arbetstidsgräns ({text})")
            elif kod in ("OVERLAPP", "DYGNSVILA") and ref and isinstance(ref[0], str):
                errors.append(f"{pid}: mindre än 11 timmar mellan pass")
            elif kod in ("DYGNSVILA", "VECKOVILA"):
                errors.append(f"{pid}: otillräcklig vila i fönster {ref[0]}–{ref[1]}")
            else:
                errors.append(f"{pid}: {text}")
    return errors


def kompetensbrist(data, assignment):
    """Saknade personer med kompetens per krav (mjukt mål, aldrig ett brott)."""
    workers, shifts = _prepare(data)
    ut = []
    for kid, slots, holders, minimum in _krav(data, shifts, workers):
        har = sum(1 for s in slots if assignment.get(s) in holders)
        if har < minimum:
            ut.append({"krav": kid, "saknas": minimum - har, "pass": slots})
    return ut


def kostnad(data, assignment):
    """Merkostnad i öre: kandidatkostnader plus mertid/övertid utöver planerad tid."""
    workers, shifts = _prepare(data)
    summa = sum(shifts[sid][5][pid][0] for sid, pid in assignment.items() if pid is not None)
    tid = defaultdict(int)
    for sid, pid in assignment.items():
        if pid is not None:
            tid[pid] += shifts[sid][2]
    for pid, w in workers.items():
        if w[6]:
            summa += w[6]*max(0, tid[pid]-w[5])
    return summa


def snabbforslag(data, max_forsok=300):
    """Egen IFS-inspirerad insättningsheuristik; enbart startvärden."""
    _integer(max_forsok, "max_forsok", 1)
    workers, shifts = _prepare(data)
    attempts = 0

    def valid(trial):
        nonlocal attempts
        if attempts >= max_forsok:
            return False
        attempts += 1
        return not kontrollera(data, trial)

    def options(sid):
        s = shifts[sid]
        return sorted((pid for pid in s[5] if _allowed(workers[pid], s)),
                      key=lambda pid: (pid != s[3], s[5][pid], pid))

    # utgångsläget (alla tillåtna ordinarie pass) prövas först i ett svep: det är nästan alltid giltigt och ger
    # lösaren ett startvärde som aldrig har fler vakanser än planen före omplaneringen
    hel = {sid: s[3] if (s[4] or s[3] in options(sid)) else None for sid, s in shifts.items()}
    if not kontrollera(data, hel):
        state = hel
    else:
        state = {sid: s[3] if s[4] else None for sid, s in shifts.items()}
        if kontrollera(data, state):
            return None
        for sid, s in shifts.items():
            if s[4] or s[3] not in options(sid):
                continue
            trial = {**state, sid: s[3]}
            if valid(trial):
                state = trial
    for sid in sorted(shifts, key=lambda s: (shifts[s][7], len(options(s)), s)):
        if state[sid] is not None or shifts[sid][4]:
            continue
        for pid in options(sid):
            trial = {**state, sid: pid}
            if valid(trial):
                state = trial
                break
            for other, assigned in state.items():
                if assigned != pid or shifts[other][4]:
                    continue
                displaced = {**trial, other: None}
                if not valid(displaced):
                    continue
                for replacement in options(other):
                    if replacement == pid:
                        continue
                    candidate = {**displaced, other: replacement}
                    if valid(candidate):
                        state = candidate
                        break
                if state[sid] is not None:
                    break
            if state[sid] is not None:
                break
    return state


# ---------------------------------------------------------------- modell

def _bygg(data, vikter=None):
    workers, shifts = _prepare(data)
    krav = _krav(data, shifts, workers)
    model = cp_model.CpModel()
    x, vacancy = {}, {}
    per = defaultdict(list)
    changes, costs, continuity, raw = [], [], [], []
    blocked = None
    for sid, s in shifts.items():
        a, b, work, old, locked, candidates, weight, optional = s[:8]
        vacancy[sid] = model.NewBoolVar(f"vakans:{sid}")
        options = [vacancy[sid]]
        for pid, (cost, penalty) in candidates.items():
            if not _allowed(workers[pid], s):
                continue
            v = x[sid, pid] = model.NewBoolVar(f"{sid}:{pid}")
            options.append(v)
            per[pid].append((a, b, work, v, locked and pid == old, s.dag, s.dygnsdel, pid != old, sid))
            costs.append(cost*v)
            continuity.append(penalty*v)
            raw.append((cost, penalty, v))
        model.AddExactlyOne(options)
        if locked:
            if (sid, old) not in x:
                blocked = f"Låst pass {sid} saknar tillåten kandidat (personen är frånvarande eller saknar behörighet)"
            else:
                model.Add(x[sid, old] == 1)
        same = vacancy[sid] if old is None else x.get((sid, old), 0)
        changes.append(weight*(1-same))
    merkostnad = []
    ett = model.NewConstant(1)
    for pid, w in workers.items():
        windows, maximum, limits, planned, rate = w.fonster, w.max, w.granser, w.planerat, w.taxa
        duties = per[pid] + [(f.start, f.slut, f.arbete, ett, True, f.dag, f.dygnsdel, False, fid) for fid, f in w.fasta]
        duties.sort(key=lambda d: (d[0], d[1]))
        konst_min = sum(d[2] for d in duties if d[4])
        model.Add(sum(d[2]*d[3] for d in duties) <= max(maximum, konst_min))
        if rate and per[pid]:
            # mertid/övertid: arbetad tid utöver planerad tid i horisonten
            extra = model.NewIntVar(0, max(maximum, konst_min), f"mertid:{pid}")
            model.Add(extra >= sum(d[2]*d[3] for d in duties) - planned)
            merkostnad.append((rate, extra))
        for a, b, m in limits:
            inne = [d for d in duties if a <= d[0] < b]
            if inne and not all(d[4] for d in inne):
                model.Add(sum(d[2]*d[3] for d in inne) <= max(m, sum(d[2] for d in inne if d[4])))
        for a, b, m in w.golv:
            inne = [d for d in duties if a <= d[0] < b]
            if m > 0:
                model.Add(sum(d[2]*d[3] for d in inne) >= m)
        for i, d in enumerate(duties):
            for e in duties[i+1:]:
                if e[0] >= d[1]+DYGNSVILA:
                    break
                if not (d[4] and e[4]):
                    model.Add(d[3]+e[3] <= 1)
        for a, b, minimum in windows:
            # Varje möjlig sammanhängande viloperiod kan börja vid fönstrets
            # start eller direkt efter ett valt pass. Testa dessa exakta gränser.
            relevant = [d for d in duties if d[0] < b and a < d[1]]
            if not relevant or all(d[4] for d in relevant):
                continue
            if not _vila_finns(a, b, minimum, [(d[0], d[1]) for d in relevant if d[4]]):
                continue  # redan brott bland låsta och fasta pass; kan inte avhjälpas här
            starts = {a} | {d[1] for d in relevant if a <= d[1] <= b-minimum}
            gaps = []
            for start in sorted(starts):
                end = start+minimum
                if end > b:
                    continue
                g = model.NewBoolVar(f"vila:{pid}:{a}:{start}")
                gaps.append(g)
                for d in relevant:
                    if d[0] < end and start < d[1]:
                        model.Add(d[3] == 0).OnlyEnforceIf(g)
            model.AddBoolOr(gaps)
        for gid, sids, mx, regel, text in w.grupper:
            inne = [d for d in duties if d[8] in sids]
            if inne and not all(d[4] for d in inne):
                model.Add(sum(d[3] for d in inne) <= max(mx, sum(1 for d in inne if d[4])))
        if w.dagregler:
            def arbetsdag(filt):
                dag = defaultdict(list)
                for d in duties:
                    if filt is None or d[6] == filt:
                        dag[d[5]].append(d)
                ut = {}
                for k, lista in dag.items():
                    if any(d[4] for d in lista):
                        ut[k] = 1
                    else:
                        v = model.NewBoolVar(f"dag:{pid}:{filt}:{k}")
                        for d in lista:
                            model.Add(v >= d[3])
                        model.Add(v <= sum(d[3] for d in lista))
                        ut[k] = v
                return ut
            cache = {}
            for regel, k, dygnsdel in w.dagregler:
                if dygnsdel not in cache:
                    cache[dygnsdel] = arbetsdag(dygnsdel)
                dag = cache[dygnsdel]
                if regel == "BLOCK_MIN":
                    for d in duties:
                        if d[7] and not d[4] and 0 < d[5] < w.dagar - 1:
                            model.Add(d[3] <= dag.get(d[5]-1, 0) + dag.get(d[5]+1, 0))
                    continue
                for d0 in sorted(dag):
                    fonster = [dag.get(d0 + i, 0) for i in range(k + 1)]
                    if all(isinstance(v, int) for v in fonster):
                        continue
                    model.Add(sum(fonster) <= max(k, sum(1 for v in fonster if isinstance(v, int) and v)))
    brist = []
    for kid, slots, holders, minimum in krav:
        har = sum(x[s, p] for s in slots for p in holders if (s, p) in x)
        saknas = model.NewIntVar(0, minimum, f"kompetens:{kid}")
        model.Add(saknas >= minimum - har)
        brist.append(saknas)
    w = {**STANDARDVIKTER, **(vikter or {})}
    for k, v in w.items():
        _integer(v, f"vikt {k}")
    kostnader = [c for c, _, _ in raw if c > 0]
    poang = [p for _, p, _ in raw if p > 0]
    norm_k = max(1, int(statistics.median(kostnader))) if kostnader else 1
    norm_p = max(1, int(statistics.median(poang))) if poang else 1
    rates = [w.taxa for w in workers.values() if w.taxa]
    norm_m = max(1, int(statistics.median(rates))*450) if rates else norm_k
    balans = (sum(1000*w["andringar"]*c for c in changes)
              + sum(max(1, round(1000*w["kostnad"]*r/norm_m))*e for r, e in merkostnad)
              + sum(round(1000*w["kostnad"]*c/norm_k)*v for c, _, v in raw if c)
              + sum(round(1000*w["kontinuitet"]*p/norm_p)*v for _, p, v in raw if p))
    objectives = {"vakanser": sum(v for sid, v in vacancy.items() if not shifts[sid][7]),
                  "kompetens": sum(brist), "andringar": sum(changes),
                  "kostnad": sum(costs) + sum(r*e for r, e in merkostnad), "kontinuitet": sum(continuity), "balans": balans}
    return model, x, vacancy, objectives, shifts, workers, krav, blocked


def _los(model, x, vacancy, shifts, goals, objectives, tid_per_steg, hint):
    if hint:
        for (sid, pid), v in x.items():
            model.AddHint(v, int(hint[sid] == pid))
        for sid, v in vacancy.items():
            model.AddHint(v, int(hint[sid] is None))
    stages, result = [], None
    for goal in goals:
        expr = objectives[goal]
        model.Minimize(expr)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = tid_per_steg
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 0
        status = solver.Solve(model)
        stage = {"mal": goal, "status": solver.StatusName(status)}
        stages.append(stage)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        score = int(solver.Value(expr))
        stage.update(varde=score, grans=int(round(solver.BestObjectiveBound())),
                     bevisad=status == cp_model.OPTIMAL)
        result = {sid: next((pid for pid in s[5] if (sid, pid) in x
                            and solver.Value(x[sid, pid])), None)
                  for sid, s in shifts.items()}
        # Vid tidsgräns kan ett bättre primärmål finnas; lås inte in ett
        # obevisat värde och fortsätt inte till lägre prioriterade mål.
        if status != cp_model.OPTIMAL:
            break
        model.Add(expr == score)
        # håll lösningen som startvärde till nästa steg
        model.ClearHints()
        for (sid, pid), v in x.items():
            model.AddHint(v, int(result[sid] == pid))
    return stages, result


def _sammanfatta(data, shifts, workers, krav, profil, stages, result, goals, t0):
    errors = kontrollera(data, result)
    if errors:
        return {"status": "VALIDERINGSFEL", "fel": errors, "steg": stages, "profil": profil}
    diffs = [{"pass": sid, "fore": shifts[sid][3], "efter": pid}
             for sid, pid in result.items() if pid != shifts[sid][3]]
    bevisad = len(stages) == len(goals) and all(s["status"] == "OPTIMAL" for s in stages)
    return {"status": "OPTIMAL" if bevisad else "FEASIBLE",
            "optimalitet": "bevisad" if bevisad else "genomforbar",
            "profil": profil, "steg": stages, "forslag": result, "andringar": diffs,
            "vakanser": [sid for sid, pid in result.items() if pid is None and not shifts[sid][7]],
            "overtaliga_vakanta": [sid for sid, pid in result.items() if pid is None and shifts[sid][7]],
            "kostnad_ore": kostnad(data, result),
            "kontinuitetspoang": sum(shifts[sid][5][pid][1] for sid, pid in result.items() if pid is not None),
            "viktad_forandring": sum(shifts[d["pass"]][6] for d in diffs),
            "kompetensbrist": kompetensbrist(data, result),
            "blockerande": forklara_vakanser(data, result),
            "sekunder": round(time.time()-t0, 2),
            "kraver_godkannande": True}


def reparera(data, profil="stabilitet", tid_per_steg=3.0, vikter=None, *, startforslag=None):
    """Lexikografisk CP-SAT. Vakans först; aldrig kringgå hårda begränsningar.

    Varje pass är en bemanningsplats, även om flera har samma tider. None betyder
    vakant. Endast kandidater i verifierad lista tillåts. Ett tidsbegränsat
    förslag märks FEASIBLE (genomförbart), aldrig optimalt utan bevis.
    """
    if profil not in PROFILER or not 0 < tid_per_steg <= 60:
        raise ValueError("Ogiltig profil eller tidsbudget")
    t0 = time.time()
    model, x, vacancy, objectives, shifts, workers, krav, blocked = _bygg(data, vikter)
    if blocked:
        return {"status": "BLOCKERAD", "orsak": blocked, "profil": profil}
    goals = ("vakanser",) + (("kompetens",) if krav else ()) + PROFILER[profil]
    hint = snabbforslag(data) if startforslag is None else startforslag
    stages, result = _los(model, x, vacancy, shifts, goals, objectives, tid_per_steg, hint)
    if result is None:
        return {"status": stages[-1]["status"] if stages else "UNKNOWN", "steg": stages, "profil": profil,
                "orsak": "Ingen lösning som håller alla hårda regler hittades inom tidsgränsen"}
    return _sammanfatta(data, shifts, workers, krav, profil, stages, result, goals, t0)


def alternativ(data, tid_per_steg=3.0, profiler=("stabilitet", "ekonomi", "kontinuitet"), vikter=None):
    return {p: reparera(data, p, tid_per_steg, vikter if p == "balanserad" else None) for p in profiler}


def avvagning(data, tid_per_steg=2.0, max_punkter=8, *, startforslag=None):
    """Avvägning mellan behovstäckning och förändringar (epsilon-metoden).

    Varje punkt: minsta antal vakanser när viktade förändringar får vara högst
    `budget`, och därefter minsta förändring. Punkterna är icke-dominerade om
    båda stegen är bevisat optimala (`bevisad`). Hårda regler gäller i alla.
    """
    _integer(max_punkter, "max_punkter", 1)
    punkter = []
    model, x, vacancy, objectives, shifts, workers, krav, blocked = _bygg(data)
    if blocked:
        return {"status": "BLOCKERAD", "orsak": blocked, "punkter": []}
    # lägsta möjliga vakanser, och minsta förändring som alls går (frånvarandes pass ändras alltid)
    hint = snabbforslag(data) if startforslag is None else startforslag
    st, res = _los(model, x, vacancy, shifts, ("vakanser",), objectives, tid_per_steg, hint)
    if res is None:
        return {"status": "UNKNOWN", "punkter": []}
    basta = (st[0]["varde"], st[0].get("bevisad", False))
    model, x, vacancy, objectives, *_ = _bygg(data)
    st, res = _los(model, x, vacancy, shifts, ("andringar",), objectives, tid_per_steg, res)
    budget = st[0]["varde"] if res is not None else 0
    hint = res or hint
    tak = sum(s[6] for s in shifts.values())
    varv = 0
    while len(punkter) < max_punkter and budget <= tak and varv < 4 * max_punkter:
        varv += 1
        model, x, vacancy, objectives, *_ = _bygg(data)
        model.Add(objectives["andringar"] <= budget)
        st, res = _los(model, x, vacancy, shifts, ("vakanser", "andringar"), objectives, tid_per_steg, hint)
        if res is None:
            break
        hint = res
        vak = st[0]["varde"]
        andr = st[1]["varde"] if len(st) > 1 and "varde" in st[1] else sum(
            shifts[s][6] for s, p in res.items() if p != shifts[s][3])
        bevisad = len(st) == 2 and all(s.get("bevisad") for s in st)
        if not punkter or vak < punkter[-1]["vakanser"]:
            punkter.append({"budget": budget, "vakanser": vak, "andringar": andr, "bevisad": bevisad,
                            "forslag": res, "fel": kontrollera(data, res)})
        if vak <= basta[0]:
            break
        # nästa budget måste alltid vara större, annars upprepas samma punkt
        budget = max(budget, andr) + 1
    return {"status": "OK", "lagsta_vakanser": basta[0], "lagsta_bevisad": basta[1], "punkter": punkter}


def forklara_vakanser(data, assignment, max_personer=12):
    """För varje kvarvarande vakans: vilka regler som hindrar varje kandidat att ta passet direkt.

    Förklaringen gäller direkt insättning i den föreslagna lösningen. Kedjor av byten
    prövas av lösaren; är vakansmålet bevisat optimalt finns ingen kedja som täcker passet
    utan att en annan vakans uppstår.
    """
    workers, shifts = _prepare(data)
    per = defaultdict(list)
    for sid, pid in assignment.items():
        if pid is not None:
            per[pid].append((sid, shifts[sid]))
    lasta = {sid for sid, s in shifts.items() if s[4]}
    ut = {}
    for sid, pid in assignment.items():
        s = shifts[sid]
        if pid is not None or s[7]:
            continue
        rader = []
        uteslutna = {u["person"]: u["orsak"] for u in next(
            (p.get("uteslutna", []) for p in data["pass"] if p["id"] == sid), [])}
        for cand in sorted(workers):
            if cand not in s[5]:
                if cand in uteslutna:
                    rader.append({"person": cand, "regler": [{"kod": "BEHORIGHET", "text": uteslutna[cand]}]})
                continue
            if not _allowed(workers[cand], s):
                rader.append({"person": cand, "regler": [{"kod": "FRANVARO", "text": "frånvarande eller inte tillgänglig"}]})
                continue
            fel = []
            for kod, text, ref in _personfel(cand, workers[cand], _alla_pass(workers[cand], per[cand] + [(sid, s)])):
                if kod in ("OVERLAPP", "DYGNSVILA") and ref and isinstance(ref[0], str):
                    if sid not in ref:
                        continue  # fanns redan före; inte orsakat av detta pass
                    annat = ref[1] if ref[0] == sid else ref[0]
                    text = f"{text} ({annat}{', låst' if annat in lasta else ''})"
                    fel.append({"kod": kod, "text": text, "pass": annat})
                else:
                    fel.append({"kod": kod, "text": text})
            if fel:
                rader.append({"person": cand, "regler": fel})
            else:
                rader.append({"person": cand, "regler": [{"kod": "BYTE", "text": "inget direkt hinder; lösningen är inte bevisat optimal, kör gärna med längre tid"}]})
        ut[sid] = rader[:max_personer]
    return ut
