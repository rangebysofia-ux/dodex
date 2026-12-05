"""Smart Repair: experimentell, datumlagd omplanering av fasta pass (MPP).

Ingen skrivning till grundschema, databas eller Heroma. Minuter på en absolut
tidslinje; anroparen ansvarar för UTC-konvertering och fullständig kontext.
"""
from collections import defaultdict
from ortools.sat.python import cp_model

PROFILER = {
    "stabilitet": ("andringar", "kostnad", "kontinuitet"),
    "ekonomi": ("kostnad", "andringar", "kontinuitet"),
    "kontinuitet": ("kontinuitet", "andringar", "kostnad"),
}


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
            rest = _integer(w["minuter"], "vila", 660)
            if not (horizon[0] <= a < b <= horizon[1]) or b - a < rest:
                raise ValueError("Vilofönster måste ligga inom horisonten och rymma vilan")
            windows.append((a, b, rest))
        # Fönster kommer från verksamhetens redan beslutade dygns- och veckobryt.
        if not any(w[2] >= 2160 for w in windows) or not any(w[2] == 660 for w in windows):
            raise ValueError("Både dygns- och veckovilofönster krävs per person")
        workers[pid] = (available, absent, windows,
                        _integer(p["max_arbetsminuter"], "max_arbetsminuter"))
    for s in data["pass"]:
        sid = s["id"]
        if not isinstance(sid, str) or not sid or sid in shifts:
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
        shifts[sid] = (a, b, work, old, bool(s.get("last")), candidates,
                       _integer(s.get("andringsvikt", 1), "andringsvikt", 1))
    return workers, shifts


def _allowed(p, s):
    available, absent, _, _ = p
    a, b = s[:2]
    return (any(x <= a and b <= y for x, y in available)
            and not any(_overlap((a, b), t) for t in absent))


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
        per[pid].append(s)
    for pid, (_, _, windows, maximum) in workers.items():
        duties = sorted(per[pid], key=lambda s: s[0])
        if sum(s[2] for s in duties) > maximum:
            errors.append(f"{pid}: arbetstidsgräns")
        for a, b in zip(duties, duties[1:]):
            if b[0] - a[1] < 660:
                errors.append(f"{pid}: mindre än 11 timmar mellan pass")
        for a, b, minimum in windows:
            cursor = a
            longest = 0
            for s in duties:
                if s[0] >= b or s[1] <= a:
                    continue
                longest = max(longest, max(a, s[0]) - cursor)
                cursor = max(cursor, min(b, s[1]))
            if max(longest, b-cursor) < minimum:
                errors.append(f"{pid}: otillräcklig vila i fönster {a}–{b}")
    return errors


def snabbforslag(data, max_forsok=300):
    """Egen IFS-inspirerad insättningsheuristik; enbart startvärden."""
    _integer(max_forsok, "max_forsok", 1)
    workers, shifts = _prepare(data)
    state = {sid: s[3] if s[4] else None for sid,s in shifts.items()}
    if kontrollera(data, state):
        return None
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

    for sid,s in shifts.items():
        if s[4] or s[3] not in options(sid):
            continue
        trial = {**state, sid:s[3]}
        if valid(trial):
            state = trial
    for sid in sorted(shifts, key=lambda s: (len(options(s)), s)):
        if state[sid] is not None or shifts[sid][4]:
            continue
        for pid in options(sid):
            trial = {**state, sid:pid}
            if valid(trial):
                state = trial
                break
            for other, assigned in state.items():
                if assigned != pid or shifts[other][4]:
                    continue
                displaced = {**trial, other:None}
                if not valid(displaced):
                    continue
                for replacement in options(other):
                    if replacement == pid:
                        continue
                    candidate = {**displaced, other:replacement}
                    if valid(candidate):
                        state = candidate
                        break
                if state[sid] is not None:
                    break
            if state[sid] is not None:
                break
    return state


def reparera(data, profil="stabilitet", tid_per_steg=3.0):
    """Lexikografisk CP-SAT. Vakans först; aldrig kringgå hårda begränsningar.

    Varje pass är en bemanningsplats, även om flera har samma tider. None betyder
    vakant. Endast kandidater i verifierad lista tillåts. Ett tidsbegränsat
    förslag märks FEASIBLE, aldrig optimalt utan bevis.
    """
    if profil not in PROFILER or not 0 < tid_per_steg <= 60:
        raise ValueError("Ogiltig profil eller tidsbudget")
    workers, shifts = _prepare(data)
    model = cp_model.CpModel()
    x, vacancy = {}, {}
    per = defaultdict(list)
    changes, costs, continuity = [], [], []
    for sid, s in shifts.items():
        a, b, work, old, locked, candidates, weight = s
        vacancy[sid] = model.NewBoolVar(f"vakans:{sid}")
        options = [vacancy[sid]]
        for pid, (cost, penalty) in candidates.items():
            if not _allowed(workers[pid], s):
                continue
            v = x[sid, pid] = model.NewBoolVar(f"{sid}:{pid}")
            options.append(v)
            per[pid].append((a, b, work, v))
            costs.append(cost*v)
            continuity.append(penalty*v)
        model.AddExactlyOne(options)
        if locked:
            if (sid, old) not in x:
                return {"status": "BLOCKERAD", "orsak": f"Låst pass {sid} saknar tillåten kandidat"}
            model.Add(x[sid, old] == 1)
        same = vacancy[sid] if old is None else x.get((sid, old), 0)
        changes.append(weight*(1-same))
    for pid, (_, _, windows, maximum) in workers.items():
        duties = sorted(per[pid], key=lambda d: (d[0], d[1]))
        model.Add(sum(d[2]*d[3] for d in duties) <= maximum)
        for i, d in enumerate(duties):
            for e in duties[i+1:]:
                if e[0] >= d[1]+660:
                    break
                model.Add(d[3]+e[3] <= 1)
        for a, b, minimum in windows:
            # Varje möjlig sammanhängande viloperiod kan börja vid fönstrets
            # start eller direkt efter ett valt pass. Testa dessa exakta gränser.
            relevant = [d for d in duties if d[0] < b and a < d[1]]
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
    objectives = {"vakanser": sum(vacancy.values()), "andringar": sum(changes),
                  "kostnad": sum(costs), "kontinuitet": sum(continuity)}
    hint = snabbforslag(data)
    if hint is not None:
        for (sid, pid), v in x.items():
            model.AddHint(v, int(hint[sid] == pid))
        for sid, v in vacancy.items():
            model.AddHint(v, int(hint[sid] is None))
    stages, result = [], None
    for goal in ("vakanser",)+PROFILER[profil]:
        expr = objectives[goal]
        model.Minimize(expr)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = tid_per_steg
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 0
        status = solver.Solve(model)
        stages.append({"mal": goal, "status": solver.StatusName(status)})
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if result is None:
                return {"status": solver.StatusName(status), "steg": stages}
            break
        score = int(solver.Value(expr))
        stages[-1]["varde"] = score
        result = {sid: next((pid for pid in s[5] if (sid,pid) in x
                            and solver.Value(x[sid,pid])), None)
                  for sid,s in shifts.items()}
        # Vid tidsgräns kan ett bättre primärmål finnas; lås inte in ett
        # obevisat värde och fortsätt inte till lägre prioriterade mål.
        if status != cp_model.OPTIMAL:
            break
        model.Add(expr == score)
    errors = kontrollera(data, result)
    if errors:
        return {"status": "VALIDERINGSFEL", "fel": errors, "steg": stages}
    diffs = [{"pass": sid, "fore": shifts[sid][3], "efter": pid}
             for sid,pid in result.items() if pid != shifts[sid][3]]
    return {"status": "OPTIMAL" if len(stages)==4 and all(s["status"]=="OPTIMAL" for s in stages) else "FEASIBLE",
            "profil": profil, "steg": stages, "forslag": result, "andringar": diffs,
            "vakanser": [sid for sid,pid in result.items() if pid is None],
            "kostnad_ore": sum(shifts[sid][5][pid][0] for sid,pid in result.items() if pid is not None),
            "kontinuitetspoang": sum(shifts[sid][5][pid][1] for sid,pid in result.items() if pid is not None),
            "viktad_forandring": sum(shifts[d["pass"]][6] for d in diffs),
            "kraver_godkannande": True}


def alternativ(data, tid_per_steg=3.0):
    return {p: reparera(data, p, tid_per_steg) for p in PROFILER}
