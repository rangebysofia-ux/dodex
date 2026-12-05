"use strict";
// Smart Repair i lättversionen: omplanering av ett godkänt och aktiverat grundschema på riktiga datum,
// helt i webbläsaren. Översättning av schemamotor/omplanering.py (adaptern) med en egen heuristisk sökning
// i stället för CP-SAT. Samma hårda regler som villkor, aldrig vikter: tillgänglighet och frånvaro, låsta
// pass, minst 11 h mellan pass, dygnsvila i varje dygnsvilofönster, veckovila 36 h, arbetstid per vecka,
// period, kalenderår och beräkningsperiod, lediga helger och fredagskväll (lokala regler), dagar i följd,
// nätter och kvällar i rad samt inga nya enstaka arbetsdagar (lokala regler). Behovet är högsta mjuka nivå:
// hellre en vakans än ett regelbrott. Resultatet granskas dessutom fristående av granskning.js.
// Lösningarna märks alltid "Genomförbar": heuristiken bevisar inte optimalitet (det gör webbtjänsten).
// Bara id-koder, aldrig namn. Används av light/sida.html tillsammans med schemawebb/statisk/smartrepair.js.

const OMPL = (() => {
  const DELAR = ["morgon", "kvall", "natt"];
  const DELNAMN = { morgon: "Dag", kvall: "Kväll", natt: "Natt" };
  const DAGNAMN = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"];
  const ORSAKER = { sjuk: "Sjuk", vab: "Vård av barn", semester: "Semester", utbildning: "Utbildning", tjanstledig: "Tjänstledig",
    annan: "Annan frånvaro", vakans: "Vakant", vakant_tjanst: "Vakant tjänst" };
  const DYGNSVILA = 660;
  const STANDARD = {
    timkostnad_kr: 300, mertidsfaktor: 1.0, overtidsfaktor: 1.8, vikariefaktor: 1.15,
    max_extra_minuter_vecka: 540, max_extra_minuter_period: 1080, max_minuter_vecka: 2880, kontextdagar: 7,
    max_extra_minuter_ar: 12000, berakningsperiod_manader: 4, max_snitt_minuter_vecka: 2880,
    tillat_enstaka_pass: false, ob: true,
    // "akut": korttidsfrånvaro (extra tid är mertid/övertid). "period": omplanering inför en period av det rullande
    // grundschemat: ingen mertid eller övertid, arbetstiden balanseras över perioden med saldo (användarens beslut)
    lage: "akut", saldo_minuter: 660,
  };
  const REGLER = { veckobryt: "mån 00:00", veckovila_minuter: 2160, rast_grans_minuter: 300, rast_minuter: 30, block_min: 2, block_max: 5,
    natt_max_i_rad: 3, kvall_max_i_rad: 3, kvall_i_rad_typ: "mjuk", helg_start: "fre 22:00", helg_slut: "mån 06:00",
    ingen_fredagskvall_fore_ledig_helg: true, morgon_start: "07:00" };
  const DAGREGLER = { BLOCK_MAX: "arbetsdagar i följd", NATT_I_RAD: "nätter i rad", KVALL_I_RAD: "kvällar i rad" };
  const MAX_DAGAR = 42;
  const PROFILTEXT = { stabilitet: "Så få ändrade pass som möjligt", ekonomi: "Lägsta merkostnad",
    kontinuitet: "Ordinarie personal och samma ansikten", balanserad: "Avvägning mellan stabilitet, ekonomi och kontinuitet" };

  class Fel extends Error {}

  // ---------------------------------------------------------------- datum och tid (dagnummer i UTC, lokal tid Europe/Stockholm)
  const dagnr = s => { const [y, m, d] = s.slice(0, 10).split("-").map(Number); return Math.round(Date.UTC(y, m - 1, d) / 864e5); };
  const iso = n => new Date(n * 864e5).toISOString().slice(0, 10);
  const veckodag = n => (new Date(n * 864e5).getUTCDay() + 6) % 7;
  const hhmm = s => { const [h, m] = String(s).split(":").map(Number); return h * 60 + m; };
  const klocka = m => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
  const lokalIso = (n, minut) => { const d = n + Math.floor(minut / 1440); return `${iso(d)}T${klocka(((minut % 1440) + 1440) % 1440)}`; };
  const naiv = s => dagnr(s) * 1440 + hhmm(s.slice(11, 16));  // lokala minuter sedan 1970
  const veckotid = s => { const [d, t] = s.split(" "); return DAGNAMN.indexOf(d) * 1440 + hhmm(t); };
  let fmt = null;
  try { fmt = new Intl.DateTimeFormat("en-US", { timeZone: "Europe/Stockholm", hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }); } catch { fmt = null; }
  const offCache = new Map();
  function offset(utcMin) {  // minuter som lokal tid ligger före UTC
    if (!fmt) return 0;
    const k = Math.floor(utcMin / 60);
    if (offCache.has(k)) return offCache.get(k);
    const p = Object.fromEntries(fmt.formatToParts(new Date(k * 3600000)).map(x => [x.type, x.value]));
    const o = Math.round((Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour % 24, +p.minute) / 60000) - k * 60);
    offCache.set(k, o); return o;
  }
  function verklig(lokalMin) {  // lokal minut -> verklig minut (UTC); vid dubbeltimmen gäller den första
    let u = lokalMin - offset(lokalMin);
    const o2 = offset(u); if (lokalMin - u !== o2) u = lokalMin - o2;
    const tidig = lokalMin - offset(lokalMin - 120);  // fold=0 som i Python
    return offset(tidig) === lokalMin - tidig ? Math.min(u, tidig) : u;
  }
  const sommartid = (s, e) => (verklig(naiv(e)) - verklig(naiv(s))) - (naiv(e) - naiv(s));
  const overlapp = (a, b, c, d) => a < d && c < b;

  // ---------------------------------------------------------------- grundschemat på datum
  function daterade(akt, korningar, n0, n1) {
    const sort = [...akt].map(a => ({ ...a, d: dagnr(a.fran_datum) })).sort((x, y) => x.d - y.d || x.id - y.id);
    const ut = [];
    for (let n = n0; n <= n1; n++) {
      const a = [...sort].reverse().find(x => x.d <= n); if (!a) continue;
      const res = korningar[a.korning_id]?.resultat; if (!res) throw new Fel(`Saknar schema för ${a.korning_id}.`);
      const N = res.veckor * 7, di = (((n - a.d) % N) + N) % N;
      for (const [pid, rad] of Object.entries(res.schema)) {
        const p = rad[di]; if (!p) continue;
        const s = hhmm(p.start); let e = hhmm(p.slut); if (e <= s) e += 1440;
        ut.push({ id: `${a.id}:${iso(n)}:${pid}`, person_id: pid, datum: iso(n), start: lokalIso(n, s), slut: lokalIso(n, e),
          dygnsdel: p.dygnsdel, pass: p, korning_id: a.korning_id });
      }
    }
    return ut;
  }
  const grundNetto = p => p.netto || (((hhmm(p.slut) - hhmm(p.start) + 1440) % 1440 || 1440) - (p.rast || 0));
  function mallFor(res, wd, del, regler) {
    const c = new Map();
    const rak = filt => { for (const rad of Object.values(res.schema)) rad.forEach((p, i) => { if (p && p.dygnsdel === del && filt(i)) { const k = JSON.stringify([p.start, p.slut, p.rast || 0, grundNetto(p)]); c.set(k, (c.get(k) || 0) + 1); } }); };
    rak(i => i % 7 === wd); if (!c.size) rak(() => true);
    if (c.size) { const [start, slut, rast, netto] = JSON.parse([...c.entries()].sort((a, b) => b[1] - a[1])[0][0]); return { start, slut, rast, netto }; }
    const std = { morgon: [regler.morgon_start || "07:00", "15:30", 30, 480], kvall: ["13:30", "22:00", 30, 480], natt: ["21:45", "06:45", 0, 540] }[del];
    return { start: std[0], slut: std[1], rast: std[2], netto: std[3] };
  }
  const dagvarden = (v, d) => { if (!v) return {}; const w = veckodag(d), namn = DAGNAMN[w]; return { ...(v.alla || {}), ...(w < 5 ? v.vardag || {} : v.helg || {}), ...(v[namn] || {}) }; };

  // ---------------------------------------------------------------- underlag
  function bygg(indata, akt, korningar, fran, till, handelser = {}, installningar = {}, godkanda = [], historik = [], saldoForslag = null) {
    const h = handelser || {};
    const inst = { ...STANDARD, ...Object.fromEntries(Object.entries(installningar || {}).filter(([, v]) => v != null)) };
    if (indata.timkostnad_kr && !(installningar || {}).timkostnad_kr) inst.timkostnad_kr = Number(indata.timkostnad_kr);
    if (!["akut", "period"].includes(inst.lage)) throw new Fel("Okänt läge för omplaneringen.");
    const periodLage = inst.lage === "period";
    if (!/^\d{4}-\d\d-\d\d$/.test(fran || "") || !/^\d{4}-\d\d-\d\d$/.test(till || "")) throw new Fel("Ogiltigt datum. Använd ÅÅÅÅ-MM-DD.");
    const start = dagnr(fran), slut = dagnr(till);
    if (slut < start) throw new Fel("Slutdatum får inte vara före startdatum.");
    if (slut - start + 1 > MAX_DAGAR) throw new Fel(`Välj en period på högst ${MAX_DAGAR} dagar.`);
    if (!akt.length) throw new Fel("Inget aktiverat grundschema gäller för perioden. Godkänn och aktivera ett schema först.");
    const forsta = akt.map(a => a.fran_datum).sort()[0];
    if (fran < forsta) throw new Fel(`Perioden börjar före det första aktiverade grundschemat (${forsta}).`);
    const kontext = inst.kontextdagar;
    const h0 = start - veckodag(start) - kontext;
    let h1 = slut + (6 - veckodag(slut)) + kontext + 1; h1 += (7 - ((h1 - h0) % 7)) % 7;
    const dagar = h1 - h0, T0 = verklig(h0 * 1440);
    const min = s => verklig(naiv(s)) - T0, lok = (d, m = 0) => verklig((h0 + d) * 1440 + m) - T0, H = lok(dagar);
    const dat = daterade(akt, korningar, h0 - 1, h1 - 1);
    const regler = { ...REGLER, ...(indata.regler || {}) };
    const personal = Object.fromEntries(indata.personal.map(p => [p.id, p]));
    const vikarier = Object.fromEntries((inst.vikarier || []).map(v => [v.id, v]));
    for (const g of godkanda || []) for (const v of g.vikarier || []) if (!vikarier[v.id]) vikarier[v.id] = v;
    for (const v in vikarier) if (personal[v]) throw new Fel(`Vikarien ${v} har samma id-kod som en medarbetare.`);
    const grunddelar = Object.fromEntries(indata.personal.map(p => [p.id, p.dygnsdelar || ["morgon", "kvall"]]));
    // dygnsbryt: egen, för nattpersonal där nattpassen oftast slutar, annars 15:00 (som granskningen föreslår för dag)
    const bryt = {};
    for (const [pid, p] of Object.entries(personal)) {
      if (p.dygnsbryt) { bryt[pid] = hhmm(p.dygnsbryt); continue; }
      if (grunddelar[pid].join() === "natt") {
        const c = new Map(); dat.filter(x => x.person_id === pid).forEach(x => c.set(x.slut.slice(11), (c.get(x.slut.slice(11)) || 0) + 1));
        bryt[pid] = c.size ? hhmm([...c.entries()].sort((a, b) => b[1] - a[1])[0][0]) : hhmm("06:45");
      } else bryt[pid] = hhmm(regler.dygnsbryt && regler.dygnsbryt !== "auto" ? regler.dygnsbryt : "15:00");
    }
    const vb = veckotid(regler.veckobryt || "mån 00:00"), veckovila = Math.max(2160, regler.veckovila_minuter || 2160);

    // händelser
    const franvaro = {}, passFranvaro = {}, vakantTjanst = new Set();
    for (const f of h.franvaro || []) {
      const orsak = f.orsak || "annan";
      if (!ORSAKER[orsak]) throw new Fel(`Okänd frånvaroorsak: ${orsak}.`);
      if (f.pass_id) { passFranvaro[f.pass_id] = orsak; continue; }
      if (!personal[f.person] && !vikarier[f.person]) throw new Fel(`Frånvaron gäller en okänd medarbetare: ${f.person}.`);
      const a = dagnr(f.fran), b = dagnr(f.till || f.fran);
      if (b < a) throw new Fel("Frånvarons slutdatum är före startdatum.");
      if (a < start || b > slut) throw new Fel(`Frånvaron för ${f.person} ligger utanför den valda perioden.`);
      (franvaro[f.person] ||= []).push([lok(a - h0), lok(b - h0 + 1), orsak]);
    }
    for (const v of h.vakanser || []) {
      if (v.pass_id) passFranvaro[v.pass_id] = "vakans";
      else if (personal[v.person]) vakantTjanst.add(v.person);
      else throw new Fel("En vakans måste ange ett pass eller en medarbetare.");
    }
    const franvaroG = {}, passFranvaroG = {}, override = {}, godkNya = {};
    for (const g of godkanda || []) {
      const sparraTid = (sid, orsak) => {
        const m = g.meta?.[sid];
        if (m?.grund != null) (franvaroG[m.grund] ||= []).push([min(m.start), min(m.slut), orsak]);
      };
      for (const f of g.handelser?.franvaro || []) {
        if (f.pass_id) {
          passFranvaroG[f.pass_id] = f.orsak || "annan";
          sparraTid(f.pass_id, passFranvaroG[f.pass_id]);
        }
        else if (personal[f.person]) (franvaroG[f.person] ||= []).push([lok(dagnr(f.fran) - h0), lok(dagnr(f.till || f.fran) - h0 + 1), f.orsak || "annan"]);
      }
      for (const v of g.handelser?.vakanser || []) if (v.pass_id) {
        passFranvaroG[v.pass_id] = "vakans";
        sparraTid(v.pass_id, "vakans");
      }
      for (const [sid, pid] of Object.entries(g.plan || {})) {
        const gm = g.meta?.[sid]; if (!gm || !gm.i_period) continue;
        if (pid != null && !personal[pid] && !vikarier[pid]) continue;
        if (pid === gm.grund && !sid.startsWith("ny:")) continue;
        override[sid] = pid;
        if (sid.startsWith("ny:")) godkNya[sid] = gm;
      }
    }
    const las = h.las || {}, lastaPass = new Set(las.pass || []), lastaDagar = new Set(las.dagar || []), lastaPers = new Set(las.personer || []);
    for (const p of lastaPers) if (!personal[p]) throw new Fel(`Okänd medarbetare att låsa: ${p}.`);
    const iPeriod = ds => ds >= fran && ds <= till;
    const allaId = new Set(dat.filter(x => iPeriod(x.datum)).map(x => x.id));
    for (const [sid, m] of Object.entries(godkNya)) if (iPeriod(m.datum)) allaId.add(sid);
    for (const sid of lastaPass) if (!allaId.has(sid)) throw new Fel(`Okänt pass att låsa: ${sid}.`);
    for (const p of Object.keys(passFranvaro)) if (!allaId.has(p)) throw new Fel(`Okänt pass: ${p}.`);

    // platser
    const meta = {}, slots = [], planerat = {}, passSparr = {}, veckoOrd = {}, planeratDag = {}, perDagDel = {};
    for (const p of dat) {
      const a = min(p.start), b = min(p.slut); if (a < 0 || b > H) continue;
      const del = p.dygnsdel, dst = sommartid(p.start, p.slut), netto = Math.max(0, grundNetto(p.pass) + dst);
      const ip = iPeriod(p.datum);
      let person = p.person_id;
      if (!personal[person]) throw new Fel(`Grundschemat har personen ${person}, som inte finns i enheten.`);
      planerat[person] = (planerat[person] || 0) + netto;
      const vk = person + "|" + Math.floor((dagnr(p.datum) - h0) / 7); veckoOrd[vk] = (veckoOrd[vk] || 0) + netto;
      planeratDag[person + "|" + p.datum] = (planeratDag[person + "|" + p.datum] || 0) + netto;
      const faktisk = p.id in override;
      if (faktisk) person = override[p.id];
      let orsak = passFranvaro[p.id] || null;
      if (person != null && (orsak || (passFranvaroG[p.id] && !faktisk))) (passSparr[person] ||= []).push([a, b]);
      if (person != null) {
        if (!orsak && vakantTjanst.has(person) && ip) orsak = "vakant_tjanst";
        if (!orsak) orsak = (franvaro[person] || []).find(([x, y]) => overlapp(a, b, x, y))?.[2] || null;
        if (!orsak && !faktisk) orsak = passFranvaroG[p.id] || (franvaroG[person] || []).find(([x, y]) => overlapp(a, b, x, y))?.[2] || null;
      }
      if (!ip && orsak) continue;
      const jour = del === "jour" || p.pass.jourdel;
      let last = !ip || !!jour || lastaPass.has(p.id) || lastaDagar.has(p.datum) || lastaPers.has(person);
      if (last && person == null) { if (!ip) continue; last = false; }
      if (last && orsak) throw new Fel(`Passet ${p.datum} för ${person} är låst men personen är registrerad som frånvarande. Lås upp passet eller ta bort frånvaron.`);
      const m = { id: p.id, datum: p.datum, dygnsdel: del, start: p.start, slut: p.slut, netto, rast: p.pass.rast || 0, grund: person,
        ursprung: faktisk ? "faktisk" : "grundschema", grundschema_person: p.person_id, i_period: ip, last, franvaro: orsak, valfri: false,
        kompetens: null, helg: veckodag(dagnr(p.datum)) >= 5, mall: null, sommartid: dst };
      meta[m.id] = m; slots.push(m);
      if (ip && DELAR.includes(del)) (perDagDel[p.datum + "|" + del] ||= []).push(m);
    }
    for (const [sid, gm] of Object.entries(godkNya)) {
      const a = min(gm.start), b = min(gm.slut); if (a < 0 || b > H) continue;
      const person = override[sid], ip = iPeriod(gm.datum);
      if (person != null && passFranvaro[sid]) (passSparr[person] ||= []).push([a, b]);
      if (!ip && person == null) continue;
      let orsak = null;
      if (person != null) orsak = passFranvaro[sid] || (franvaro[person] || []).find(([x, y]) => overlapp(a, b, x, y))?.[2] || (vakantTjanst.has(person) && ip ? "vakant_tjanst" : null);
      if (!ip && orsak) continue;
      const last = person != null && (!ip || lastaPass.has(sid) || lastaDagar.has(gm.datum) || lastaPers.has(person));
      if (last && orsak) throw new Fel(`Passet ${gm.datum} för ${person} är låst men personen är registrerad som frånvarande.`);
      const m = { ...gm, grund: person, ursprung: "faktisk", grundschema_person: null, i_period: ip, last, franvaro: orsak, valfri: false, mall: null };
      meta[sid] = m; slots.push(m);
      if (ip && DELAR.includes(m.dygnsdel)) (perDagDel[m.datum + "|" + m.dygnsdel] ||= []).push(m);
    }
    // behov och nya platser
    const andring = {}, extraInfo = {};
    for (const g of godkanda || []) for (const b of g.handelser?.behov || []) {
      const k = b.datum + "|" + b.dygnsdel;
      andring[k] = (andring[k] || 0) + Number(b.andring);
    }
    const kompetenser = new Set((indata.kompetenser || []).map(k => k.id));
    for (const b of h.behov || []) {
      if (!DELAR.includes(b.dygnsdel)) throw new Fel(`Okänd dygnsdel: ${b.dygnsdel}.`);
      if (!iPeriod(b.datum)) throw new Fel(`Behovsändringen ${b.datum} ligger utanför perioden.`);
      const antal = parseInt(b.andring) || 0;
      if (b.kompetens && (!kompetenser.has(b.kompetens) || antal <= 0)) throw new Fel("Välj en registrerad kompetens för ett ökat behov.");
      const k = b.datum + "|" + b.dygnsdel; andring[k] = (andring[k] || 0) + antal;
      if (antal > 0 && (b.kompetens || b.start)) (extraInfo[k] ||= []).push(...Array(antal).fill(b));
    }
    const aktiva = [...akt].sort((a, b) => b.fran_datum.localeCompare(a.fran_datum) || Number(b.id) - Number(a.id));
    const behovDag = {};
    let nr = 0;
    for (let n = start; n <= slut; n++) {
      const ds = iso(n), res = korningar[aktiva.find(a => a.fran_datum <= ds)?.korning_id]?.resultat, bas = dagvarden(indata.behov, n);
      for (const del of DELAR) {
        const k = ds + "|" + del, ordinarie = Number(bas[del] || 0), behov = Math.max(0, ordinarie + (andring[k] || 0));
        behovDag[k] = { ordinarie, behov, andring: andring[k] || 0 };
        const befintliga = perDagDel[k] || [];
        const extra = extraInfo[k] || [];
        if (extra.length > behov) throw new Fel(`Fler specificerade pass än det totala behovet ${ds} (${DELNAMN[del]}).`);
        const antal = Math.max(extra.length, behov - befintliga.length);
        for (let i = 0; i < antal; i++) {
          const info = extra[i] || {};
          let mall = mallFor(res, veckodag(n), del, regler);
          if (info.start && info.slut) { const s = hhmm(info.start); let e = hhmm(info.slut); if (e <= s) e += 1440; const r = e - s > 300 && del !== "natt" ? 30 : 0; mall = { start: info.start, slut: info.slut, rast: r, netto: e - s - r }; }
          nr++; while (meta[`ny:${ds}:${del}:${nr}`]) nr++;
          const s = hhmm(mall.start); let e = hhmm(mall.slut); if (e <= s) e += 1440;
          const ps = lokalIso(n, s), pe = lokalIso(n, e), dst = sommartid(ps, pe);
          const ny = i < extra.length || (!extra.length && (andring[k] || 0) > 0 && befintliga.length >= ordinarie);
          const m = { id: `ny:${ds}:${del}:${nr}`, datum: ds, dygnsdel: del, grundschema_person: null, start: ps, slut: pe,
            netto: Math.max(0, mall.netto + dst), rast: mall.rast, grund: null, sommartid: dst, ursprung: ny ? "behovsokning" : "vakans_grund",
            i_period: true, last: false, franvaro: null, valfri: false, kompetens: info.kompetens || null, helg: veckodag(n) >= 5, mall: null };
          meta[m.id] = m; slots.push(m); befintliga.push(m);
        }
        const overskott = befintliga.length - behov;
        if (overskott > 0) {
          befintliga.filter(m => !m.last && !m.kompetens)
            .sort((x, y) => ((x.franvaro == null) - (y.franvaro == null)) || (x.id < y.id ? -1 : 1))
            .slice(0, overskott).forEach(m => { m.valfri = true; });
        }
      }
    }

    // personer: vila, arbetstid, referensperioder, lokala regler
    const tk = Number(inst.timkostnad_kr), tkPerson = {};
    const folk = [...Object.keys(personal).map(pid => [pid, false]), ...Object.keys(vikarier).map(v => [v, true])];
    for (const [pid, vik] of folk) tkPerson[pid] = Number((vik ? vikarier[pid] : personal[pid]).timkostnad_kr || tk);
    const extraHist = faktiskExtra(historik), perioder = referensperioder(h0, h1, inst.berakningsperiod_manader);
    const planUtanfor = {};
    perioder.forEach(([typ, pa, pb], i) => {
      if (typ !== "berakningsperiod") return;
      let ref = []; try { ref = daterade(akt, korningar, pa, pb - 1).filter(x => !(dagnr(x.datum) >= h0 && dagnr(x.datum) < h1)); } catch { ref = []; }
      for (const x of ref) planUtanfor[x.person_id + "|" + i] = (planUtanfor[x.person_id + "|" + i] || 0) + Math.max(0, grundNetto(x.pass) + sommartid(x.start, x.slut));
    });
    const P = {}, referens = {};
    // periodläget: bas = arbetstid i perioden efter störningarna; frånvarons pass behöver inte tas igen
    // (semester och utbildning räknas som arbetstid med passets tid i grundschemat)
    const saldoBas = {}, saldoGr = {}, saldoInfo = {};
    if (periodLage) {
      const egna = inst.saldo || {}, forslag = saldoForslag || {}, ram = Number(inst.saldo_minuter);
      for (const pid of Object.keys(personal)) {
        let bas = 0; const kredit = {};
        for (const m of slots) if (m.i_period && m.grund === pid) {
          if (!m.franvaro) bas += m.netto;
          else if (m.franvaro !== "vakans" && m.franvaro !== "vakant_tjanst") kredit[m.franvaro] = (kredit[m.franvaro] || 0) + m.netto;
        }
        let inn = egna[pid] ?? forslag[pid] ?? 0;
        inn = Math.round(Number(inn));
        if (!Number.isFinite(inn)) throw new Fel(`Saldot för ${pid} måste vara ett tal i minuter.`);
        const lo = Math.min(-ram - inn, 0), hi = Math.max(ram - inn, 0);
        saldoBas[pid] = bas; saldoGr[pid] = [lo, hi];
        saldoInfo[pid] = { ingaende: inn, forslag: Math.round(Number(forslag[pid] || 0)), bas_minuter: bas, kredit,
          arbetstid_minuter: (kredit.semester || 0) + (kredit.utbildning || 0), min_minuter: Math.max(0, bas + lo), max_minuter: bas + hi };
      }
    }
    const dagbryt = hhmm("15:00");
    for (const [pid, vik] of folk) {
      const b0 = vik ? dagbryt : bryt[pid];
      const fonster = [];
      for (let d = 0; d < dagar; d++) if (lok(d + 1, b0) <= H) fonster.push([lok(d, b0), lok(d + 1, b0), DYGNSVILA]);
      for (let w = 0; w < Math.floor(dagar / 7); w++) if (lok((w + 1) * 7, vb) <= H) fonster.push([lok(w * 7, vb), lok((w + 1) * 7, vb), veckovila]);
      const gr = [], golv = []; let maximum, rate = 0, plan = 0;
      if (vik) {
        maximum = (vikarier[pid].max_pass || 5) * 600;
        for (let w = 0; w < dagar / 7; w++) gr.push([lok(w * 7), lok((w + 1) * 7), Math.min(2400, inst.max_minuter_vecka)]);
      } else {
        plan = planerat[pid] || 0;
        if (periodLage) {
          const [lo, hi] = saldoGr[pid], pa = lok(start - h0), pb = lok(slut - h0 + 1);
          maximum = plan + Math.max(0, hi);
          for (let w = 0; w < dagar / 7; w++) gr.push([lok(w * 7), lok((w + 1) * 7), Math.max(veckoOrd[pid + "|" + w] || 0, inst.max_minuter_vecka)]);
          gr.push([pa, pb, Math.max(0, saldoBas[pid] + hi)]);
          if (saldoBas[pid] + lo > 0) golv.push([pa, pb, saldoBas[pid] + lo]);
        } else {
          maximum = plan + inst.max_extra_minuter_period;
          for (let w = 0; w < dagar / 7; w++) {
            const tak = Math.min(inst.max_minuter_vecka, (veckoOrd[pid + "|" + w] || 0) + inst.max_extra_minuter_vecka);
            gr.push([lok(w * 7), lok((w + 1) * 7), Math.max(veckoOrd[pid + "|" + w] || 0, tak)]);
          }
          const faktor = Number(personal[pid].grad ?? 1) >= 0.999 ? inst.overtidsfaktor : inst.mertidsfaktor;
          rate = Math.round(tkPerson[pid] * faktor * 100 / 60);
        }
        perioder.forEach(([typ, pa, pb], i) => {
          const da = Math.max(pa, h0), db = Math.min(pb, h1); if (da >= db) return;
          const inne = Object.entries(planeratDag).filter(([k]) => { const [q, d] = k.split("|"); return q === pid && d >= iso(da) && d < iso(db); }).reduce((s, [, x]) => s + x, 0);
          const utanforExtra = Object.entries(extraHist[pid] || {}).filter(([d]) => d >= iso(pa) && d < iso(pb) && !(d >= iso(h0) && d < iso(h1))).reduce((s, [, x]) => s + x, 0);
          if (typ === "ar" && periodLage) return;  // periodomplanering ger ingen mertid eller övertid
          if (typ === "ar") {
            const tak = inst.max_extra_minuter_ar, kvar = tak - utanforExtra;
            gr.push([lok(da - h0), lok(db - h0), Math.max(0, inne + Math.max(0, kvar))]);
            (referens[pid] ||= []).push({ typ, fran: iso(pa), till: iso(pb - 1), tak_minuter: tak, anvant_minuter: utanforExtra, kvar_minuter: Math.max(0, kvar), planerat_i_horisont: inne });
          } else {
            const tak = Math.round(inst.max_snitt_minuter_vecka * (pb - pa) / 7), utanfor = (planUtanfor[pid + "|" + i] || 0) + utanforExtra;
            gr.push([lok(da - h0), lok(db - h0), Math.max(0, tak - utanfor)]);
            (referens[pid] ||= []).push({ typ, fran: iso(pa), till: iso(pb - 1), tak_minuter: tak, anvant_minuter: utanfor, kvar_minuter: Math.max(0, tak - utanfor), planerat_i_horisont: inne });
          }
        });
      }
      const fr = [...(franvaro[pid] || []), ...(franvaroG[pid] || [])].map(([a, b]) => [a, b]).concat(passSparr[pid] || []);
      if (vakantTjanst.has(pid)) fr.push([lok(start - h0), lok(slut - h0 + 1)]);
      const dr = [];
      if (!vik) {
        if (Number(regler.block_max)) dr.push(["BLOCK_MAX", Number(regler.block_max), null]);
        if (grunddelar[pid].join() === "natt" && Number(regler.natt_max_i_rad)) dr.push(["NATT_I_RAD", Number(regler.natt_max_i_rad), "natt"]);
        if (Number(regler.kvall_max_i_rad) && regler.kvall_i_rad_typ === "hard") dr.push(["KVALL_I_RAD", Number(regler.kvall_max_i_rad), "kvall"]);
        if (Number(regler.block_min) >= 2 && !inst.tillat_enstaka_pass) dr.push(["BLOCK_MIN", 0, null]);
      }
      P[pid] = { id: pid, vik, franvaro: fr, fonster, max: maximum, granser: gr, golv, planerat: plan, taxa: rate, dagregler: dr, grupper: [], dagar };
    }
    // lediga helger (lokal regel 5b) och ingen fredagskväll före ledig helg (5)
    const hs = veckotid(regler.helg_start), he = veckotid(regler.helg_slut), ledigaHelger = {};
    for (const [pid, pers] of Object.entries(personal)) {
      const extra = Number(pers.extra_helgpass || 0), extraSids = [];
      for (let w = 0; w < Math.floor(dagar / 7); w++) {
        const wa = lok(w * 7, hs), wb = Math.min(H, lok((w + 1) * 7, he));
        if (slots.some(m => m.grund === pid && overlapp(wa, wb, min(m.start), min(m.slut)))) continue;
        const fre = iso(h0 + w * 7 + 4);
        (ledigaHelger[pid] ||= []).push(fre);
        const helgpass = [], fredag = [];
        for (const m of slots) {
          if (m.grund === pid || !m.i_period) continue;
          if (regler.ingen_fredagskvall_fore_ledig_helg && m.datum === fre && (m.dygnsdel === "kvall" || m.dygnsdel === "natt")) fredag.push(m.id);
          else if (overlapp(wa, wb, min(m.start), min(m.slut))) (extra && veckodag(dagnr(m.datum)) < 5 ? fredag : helgpass).push(m.id);
        }
        const vecka = isoVecka(h0 + w * 7);
        if (fredag.length && extra) P[pid].grupper.push(["fredag:" + w, new Set(fredag), 0, "HELG", `ledig helg vecka ${vecka} enligt grundschemat: inget pass fredag kväll eller in i helgen (lokal regel)`]);
        else helgpass.push(...fredag);
        if (helgpass.length) {
          P[pid].grupper.push(["helg:" + w, new Set(helgpass), extra ? 1 : 0, "HELG", `ledig helg vecka ${vecka} enligt grundschemat (varannan helg, lokal regel)${extra ? "; högst ett extra helgpass" : ""}`]);
          if (extra) extraSids.push(...helgpass);
        }
      }
      if (extra && extraSids.length) P[pid].grupper.push(["extra_helg", new Set(extraSids), extra, "HELG", `högst ${extra} extra helgpass (undantag för medarbetaren)`]);
    }
    // kandidater
    const komp = {}; for (const p of indata.personal) komp[p.id] = new Set(p.kompetenser || []); for (const v of Object.values(vikarier)) komp[v.id] = new Set(v.kompetenser || []);
    const delarFor = {}; for (const [pid, d] of Object.entries(grunddelar)) delarFor[pid] = new Set(d); for (const v of Object.values(vikarier)) delarFor[v.id] = new Set(v.dygnsdelar || ["morgon", "kvall"]);
    const grundDag = {}; for (const m of slots) if (m.grund) (grundDag[m.grund] ||= new Set()).add(m.datum + "|" + m.dygnsdel);
    const team = Object.fromEntries(indata.personal.map(p => [p.id, p.team || p.hemteam]));
    const prognos = indata.ob_prognos_procent ?? (typeof OB !== "undefined" ? OB.STANDARD_PROGNOS : 3);
    const obInfo = { kr: 0, prognos: false, saknar_niva: false };
    const S = {};
    for (const m of slots) {
      const a = min(m.start), b = min(m.slut);
      let obKr = 0;
      if (inst.ob && m.i_period && typeof OB !== "undefined") {
        for (const x of OB.pass(OB.frånText(m.datum), { start: m.start.slice(11, 16), slut: m.slut.slice(11, 16), rast: m.rast }, prognos)) {
          if (x.niva) { obKr += x.min / 60 * x.niva[x.kat]; if (x.niva.prognos) obInfo.prognos = true; } else obInfo.saknar_niva = true;
        }
      }
      m.ob_kr = Math.round(obKr * 100) / 100;
      const kand = new Map(), ute = [];
      for (const [pid, vik] of folk) {
        if (m.last) { if (pid === m.grund) kand.set(pid, [0, 0]); continue; }
        if (pid === m.grund) { kand.set(pid, [0, 0]); continue; }
        if (lastaPers.has(pid)) { ute.push({ person: pid, orsak: "medarbetaren är låst och får inga nya pass" }); continue; }
        if (!delarFor[pid].has(m.dygnsdel)) { ute.push({ person: pid, orsak: `arbetar inte ${(DELNAMN[m.dygnsdel] || m.dygnsdel).toLowerCase()}` }); continue; }
        if (m.kompetens && !komp[pid].has(m.kompetens)) { ute.push({ person: pid, orsak: `saknar kompetensen ${m.kompetens}` }); continue; }
        let cost, kont;
        if (vik) { cost = Math.round(m.netto * tkPerson[pid] * inst.vikariefaktor * 100 / 60 + obKr * 100); kont = 5; }
        else {
          cost = Math.round(obKr * 100);
          const d = dagnr(m.datum), g = grundDag[pid] || new Set();
          kont = g.has(iso(d - 1) + "|" + m.dygnsdel) || g.has(iso(d + 1) + "|" + m.dygnsdel) ? 1 : 2;
          if (m.grund && team[m.grund] && team[pid] && team[m.grund] !== team[pid]) kont += 1;
        }
        kand.set(pid, [cost, kont]);
      }
      S[m.id] = { id: m.id, a, b, arbete: Math.min(m.netto, Math.max(1, b - a)) || 1, grund: m.grund, last: m.last, valfri: m.valfri,
        dag: dagnr(m.datum) - h0, del: m.dygnsdel, kand, ute };
    }
    const krav = [];
    for (let n = start; n <= slut; n++) for (const k of indata.kompetenskrav || []) {
      const per = dagvarden(k.behov, n);
      for (const [del, antal] of Object.entries(per)) {
        if (!antal) continue;
        const ids = slots.filter(m => m.datum === iso(n) && m.dygnsdel === del && !m.valfri).map(m => m.id);
        if (ids.length) krav.push({ id: `${k.id || k.kompetens}:${iso(n)}:${del}`, pass: ids, personer: new Set(Object.keys(komp).filter(p => komp[p].has(k.kompetens))), minst: Number(antal) });
      }
    }
    return {
      meta, t0: iso(h0), fran, till, horisont: [iso(h0), iso(h1)],
      behov: Object.fromEntries(Object.entries(behovDag).map(([k, v]) => [k, v])),
      installningar: Object.fromEntries(Object.entries(inst).filter(([k]) => k !== "vikarier")), vikarier: Object.values(vikarier),
      personal: indata.personal.map(p => ({ id: p.id, grad: p.grad ?? 1, dygnsdelar: grunddelar[p.id], kompetenser: [...komp[p.id]].sort(), team: team[p.id] || null })),
      externa: {}, referens, lediga_helger: ledigaHelger,
      lokala_regler: { block_max: regler.block_max, natt_max_i_rad: regler.natt_max_i_rad, kvall_max_i_rad: regler.kvall_i_rad_typ === "hard" ? regler.kvall_max_i_rad : null,
        block_min: inst.tillat_enstaka_pass ? null : regler.block_min, helg: true, fredagskvall: !!regler.ingen_fredagskvall_fore_ledig_helg },
      avvikelser: inst.tillat_enstaka_pass && Number(regler.block_min) >= 2 ? ["Enstaka extrapass tillåts i den här omplaneringen (lokal regel om block minst 2 dagar är avstängd)."] : [],
      ob: obInfo, tidszon: fmt ? "Europe/Stockholm" : null, rastregel: { grans: regler.rast_grans_minuter, minuter: regler.rast_minuter },
      lage: inst.lage, saldo: periodLage ? saldoInfo : null,
      _los: { P, S, krav, H, tkPerson, regler, indata },
    };
  }
  function isoVecka(n) { const d = new Date(n * 864e5), t = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())); const dn = (t.getUTCDay() + 6) % 7; t.setUTCDate(t.getUTCDate() - dn + 3); const f = new Date(Date.UTC(t.getUTCFullYear(), 0, 4)); return 1 + Math.round(((t - f) / 864e5 - 3 + ((f.getUTCDay() + 6) % 7)) / 7); }
  function faktiskExtra(historik) {
    const perDatum = {};
    for (const g of historik || []) {
      if (g.lage === "period") continue;  // periodomplanering är planering inom perioden, inte mertid eller övertid
      const arb = {}, plan = {}, datum = new Set();
      for (const [sid, m] of Object.entries(g.meta || {})) {
        if (!m.i_period) continue; datum.add(m.datum);
        const pid = (g.plan || {})[sid];
        if (pid) arb[pid + "|" + m.datum] = (arb[pid + "|" + m.datum] || 0) + m.netto;
        if (m.grundschema_person) plan[m.grundschema_person + "|" + m.datum] = (plan[m.grundschema_person + "|" + m.datum] || 0) + m.netto;
      }
      for (const d of datum) { perDatum[d] = {}; for (const k of new Set([...Object.keys(arb), ...Object.keys(plan)])) { const [pid, dd] = k.split("|"); if (dd === d) perDatum[d][pid] = Math.max(0, (arb[k] || 0) - (plan[k] || 0)); } }
    }
    const ut = {};
    for (const [d, rad] of Object.entries(perDatum)) for (const [pid, x] of Object.entries(rad)) if (x) (ut[pid] ||= {})[d] = x;
    return ut;
  }
  function referensperioder(h0, h1, manader) {
    const ut = [], y0 = Number(iso(h0).slice(0, 4)), y1 = Number(iso(h1 - 1).slice(0, 4));
    for (let y = y0; y <= y1; y++) ut.push(["ar", dagnr(`${y}-01-01`), dagnr(`${y + 1}-01-01`)]);
    const m = Math.max(1, Math.min(12, Number(manader) || 4)), [y, mm] = iso(h0).split("-").map(Number);
    let ar = y, man = Math.floor((mm - 1) / m) * m + 1;
    while (dagnr(`${ar}-${String(man).padStart(2, "0")}-01`) < h1) {
      const a = dagnr(`${ar}-${String(man).padStart(2, "0")}-01`); let nm = man + m, na = ar; while (nm > 12) { nm -= 12; na++; }
      ut.push(["berakningsperiod", a, dagnr(`${na}-${String(nm).padStart(2, "0")}-01`)]); ar = na; man = nm;
    }
    return ut;
  }

  // ---------------------------------------------------------------- hårda regler för en person (samma som smart_repair._personfel)
  function vilaFinns(a, b, minimum, iv) {
    let cur = a, langst = 0;
    for (const [s, e] of [...iv].sort((x, y) => x[0] - y[0])) { if (s >= b || e <= a) continue; langst = Math.max(langst, Math.max(a, s) - cur); cur = Math.max(cur, Math.min(b, e)); }
    return Math.max(langst, b - cur) >= minimum;
  }
  function personfel(p, duties) {  // duties: [S]
    const fel = [], d = [...duties].sort((x, y) => x.a - y.a), konst = d.filter(s => s.last);
    const sum = l => l.reduce((t, s) => t + s.arbete, 0);
    const total = sum(d);
    if (total > Math.max(p.max, sum(konst))) fel.push({ kod: "ARBETSTID", text: `${+(total / 60).toFixed(2)} h arbete, högst ${+(p.max / 60).toFixed(2)} h i perioden` });
    for (const [a, b, m] of p.granser) {
      const inne = d.filter(s => a <= s.a && s.a < b), x = sum(inne);
      if (x > Math.max(m, sum(inne.filter(s => s.last)))) fel.push({ kod: "ARBETSTID", text: `${+(x / 60).toFixed(2)} h ${b - a > 8 * 1440 ? "i referensperioden" : "i veckan"}, högst ${+(m / 60).toFixed(2)} h` });
    }
    for (const [a, b, m] of p.golv || []) {
      const x = sum(d.filter(s => a <= s.a && s.a < b));
      if (x < m) fel.push({ kod: "ARBETSTID", text: `${+(x / 60).toFixed(2)} h i perioden, minst ${+(m / 60).toFixed(2)} h (saldo)` });
    }
    for (let i = 0; i < d.length; i++) for (let j = i + 1; j < d.length; j++) {
      const x = d[i], y = d[j]; if (y.a >= x.b + DYGNSVILA) break;
      if (x.last && y.last) continue;
      if (y.a < x.b) fel.push({ kod: "OVERLAPP", text: "passen överlappar", par: [x.id, y.id] });
      else if (j === i + 1 || y.a - x.b < DYGNSVILA) fel.push({ kod: "DYGNSVILA", text: `bara ${((y.a - x.b) / 60).toFixed(1).replace(".", ",")} h vila mellan passen (minst 11 h)`, par: [x.id, y.id] });
    }
    for (const [a, b, mn] of p.fonster) {
      if (vilaFinns(a, b, mn, d.map(s => [s.a, s.b]))) continue;
      if (!vilaFinns(a, b, mn, konst.map(s => [s.a, s.b]))) continue;
      fel.push({ kod: mn >= 2160 ? "VECKOVILA" : "DYGNSVILA", text: `ingen sammanhängande vila på ${mn / 60} h i fönstret` });
    }
    for (const [gid, sids, mx, regel, text] of p.grupper) {
      const n = d.filter(s => sids.has(s.id)).length;
      if (n > Math.max(mx, konst.filter(s => sids.has(s.id)).length)) fel.push({ kod: regel, text, grupp: gid });
    }
    for (const [regel, k, del] of p.dagregler) {
      if (regel === "BLOCK_MIN") {
        const arb = new Set(d.map(s => s.dag));
        for (const s of d) if (s.grund !== p.id && !s.last && s.dag > 0 && s.dag < p.dagar - 1 && !arb.has(s.dag - 1) && !arb.has(s.dag + 1))
          fel.push({ kod: "BLOCK_MIN", text: "enstaka arbetsdag (block minst 2 dagar, lokal regel)", pass: s.id });
        continue;
      }
      const dagar = [...new Set(d.filter(s => !del || s.del === del).map(s => s.dag))].sort((x, y) => x - y);
      const kd = new Set(konst.filter(s => !del || s.del === del).map(s => s.dag));
      let i = 0;
      while (i < dagar.length) {
        let j = i; while (j + 1 < dagar.length && dagar[j + 1] === dagar[j] + 1) j++;
        const langd = j - i + 1, d0 = dagar[i];
        if (langd > k) {
          let bryter = false;
          for (let o = 0; o + k < langd && !bryter; o++) for (let q = 0; q <= k; q++) if (!kd.has(d0 + o + q)) { bryter = true; break; }
          if (bryter) fel.push({ kod: regel, text: `${langd} ${DAGREGLER[regel]} (högst ${k}, lokal regel)` });
        }
        i = j + 1;
      }
    }
    return fel;
  }
  const tillaten = (p, s) => !p.franvaro.some(([x, y]) => overlapp(s.a, s.b, x, y));

  // ---------------------------------------------------------------- heuristisk sökning
  function los(U, profil = "stabilitet", sekunder = 2, vikter = null) {
    const t0 = Date.now(), slut = t0 + Math.max(0.2, sekunder) * 1000;
    const { P, S } = U._los, w = { andringar: 2, kostnad: 1, kontinuitet: 1, ...(vikter || {}) };
    const plan = {}, duties = {};
    for (const pid in P) duties[pid] = [];
    for (const [sid, m] of Object.entries(U.meta)) { plan[sid] = m.franvaro ? null : m.grund; if (plan[sid]) duties[plan[sid]].push(S[sid]); }
    const tid = pid => duties[pid].reduce((t, s) => t + s.arbete, 0);
    const ok = (pid, extra, bort = null) => {
      const l = duties[pid].filter(s => s !== bort).concat(extra ? [extra] : []);
      return !personfel(P[pid], l).length;
    };
    const kandidater = s => [...s.kand.keys()].filter(pid => tillaten(P[pid], s));
    const kostnadFor = (pid, s) => { const p = P[pid]; const [c] = s.kand.get(pid); const t = tid(pid); return c + p.taxa * (Math.max(0, t + s.arbete - p.planerat) - Math.max(0, t - p.planerat)); };
    const poang = (pid, s) => {
      const [, kont] = s.kand.get(pid), kost = kostnadFor(pid, s), andr = pid === s.grund ? 0 : 1;
      const kompBonus = kravGrupp[s.id]?.some(k => k.personer.has(pid) && saknas(k) > 0) ? -1e9 : 0;
      if (profil === "ekonomi") return kompBonus + kost * 10 + andr * 1e-3 + kont * 1e-6;
      if (profil === "kontinuitet") return kompBonus + kont * 1e8 + andr * 1e7 + kost * 1e-3;
      if (profil === "balanserad") return kompBonus + w.andringar * andr * 1000 + w.kostnad * kost / 50 + w.kontinuitet * kont * 300;
      return kompBonus + andr * 1e9 + kost + kont * 1e-3;
    };
    const kravGrupp = {};
    for (const k of U._los.krav) for (const sid of k.pass) (kravGrupp[sid] ||= []).push(k);
    const saknas = k => k.minst - k.pass.filter(sid => k.personer.has(plan[sid])).length;
    const satt = (sid, pid) => { const s = S[sid], gammal = plan[sid]; if (gammal) duties[gammal] = duties[gammal].filter(x => x !== s); plan[sid] = pid; if (pid) duties[pid].push(s); };
    const vakanta = () => Object.keys(plan).filter(sid => plan[sid] == null && !S[sid].valfri && !S[sid].last && U.meta[sid].i_period)
      .sort((x, y) => kandidater(S[x]).length - kandidater(S[y]).length || S[x].a - S[y].a);
    // 1) direkt insättning; 2) bytkedjor: kandidaten lämnar ett av sina pass, som i sin tur placeras (rekursivt, djup 3)
    const flyttbara = (pid, s) => duties[pid].filter(t => !t.last && t !== s && U.meta[t.id].i_period && Math.abs(t.a - s.a) < 8 * 1440)
      .sort((x, y) => (y.valfri - x.valfri) || Math.abs(x.a - s.a) - Math.abs(y.a - s.a));
    function placera(s, djup, besokta, slump) {
      const kand = kandidater(s).filter(pid => !besokta.has(pid)).sort((x, y) => poang(x, s) - poang(y, s) + (slump ? (Math.random() - 0.5) * slump : 0));
      const direkt = kand.find(pid => ok(pid, s));
      if (direkt) { satt(s.id, direkt); return true; }
      if (djup <= 0 || Date.now() > slut) return false;
      for (const pid of kand) {
        for (const t of flyttbara(pid, s)) {
          if (Date.now() > slut) return false;
          if (!ok(pid, s, t)) continue;
          satt(t.id, null); satt(s.id, pid);
          if (t.valfri) return true;  // överbemannat pass: personen kan släppas utan ersättare
          const b2 = new Set(besokta); b2.add(pid);
          if (placera(t, djup - 1, b2, slump)) return true;
          satt(s.id, null); satt(t.id, pid);
        }
      }
      return false;
    }
    const kor = slump => {
      let andrat = true, varv = 0;
      while (andrat && Date.now() < slut && varv++ < 4) {
        andrat = false;
        const l = vakanta(); if (slump) l.sort(() => Math.random() - 0.5);
        for (const sid of l) { if (Date.now() > slut) break; if (plan[sid] == null && placera(S[sid], 3, new Set(), slump)) andrat = true; }
      }
    };
    const varde = () => { const v = vakanta().length, k = U._los.krav.reduce((t, x) => t + Math.max(0, saknas(x)), 0);
      let m = 0; for (const [sid, pid] of Object.entries(plan)) if (pid && pid !== S[sid].grund) m += poang(pid, S[sid]) - (S[sid].grund && S[sid].kand.has(S[sid].grund) ? 0 : 0);
      return [v, k, m]; };
    const battreAn = (x, y) => x[0] < y[0] || (x[0] === y[0] && (x[1] < y[1] || (x[1] === y[1] && x[2] < y[2] - 1e-6)));
    kor(0);
    let bast = { ...plan }, bastV = varde();
    const start = { ...Object.fromEntries(Object.entries(U.meta).map(([sid, m]) => [sid, m.franvaro ? null : m.grund])) };
    // omstarter med slumpad ordning inom tidsgränsen, så länge det finns vakanser kvar
    let n = 0;
    while (bastV[0] > 0 && Date.now() < slut - 50 && n++ < 200) {
      for (const sid of Object.keys(plan)) satt(sid, start[sid]);
      kor(n % 2 ? 3 : 1e3);
      const v = varde(); if (battreAn(v, bastV)) { bast = { ...plan }; bastV = v; }
    }
    for (const sid of Object.keys(plan)) satt(sid, bast[sid]);
    // 3) förbättring: byt person på ändrade pass om profilens mål blir bättre och reglerna håller
    if (profil !== "stabilitet") {
      let battre = true;
      while (battre && Date.now() < slut) {
        battre = false;
        for (const sid of Object.keys(plan)) {
          const s = S[sid], nu = plan[sid];
          if (!nu || s.last || nu === s.grund || !U.meta[sid].i_period) continue;
          satt(sid, null);
          const kand = kandidater(s).sort((x, y) => poang(x, s) - poang(y, s));
          const bast = kand.find(pid => ok(pid, s));
          satt(sid, bast && poang(bast, s) < poang(nu, s) - 1e-9 ? bast : nu);
          if (plan[sid] !== nu) battre = true;
        }
      }
    }
    return { plan, sekunder: Math.round((Date.now() - t0) / 10) / 100 };
  }

  function kontrollera(U, plan) {
    const { P, S } = U._los, per = {}, fel = [];
    for (const [sid, pid] of Object.entries(plan)) {
      const s = S[sid];
      if (s.last && pid !== s.grund) fel.push(`${sid}: låst pass ändrat`);
      if (!pid) continue;
      if (!s.kand.has(pid) || !tillaten(P[pid], s)) { fel.push(`${sid}: otillåten kandidat`); continue; }
      (per[pid] ||= []).push(s);
    }
    for (const pid in P) for (const f of personfel(P[pid], per[pid] || [])) fel.push(`${pid}: ${f.text}`);
    return fel;
  }
  function kompetensbrist(U, plan) {
    return U._los.krav.map(k => ({ krav: k.id, saknas: k.minst - k.pass.filter(s => k.personer.has(plan[s])).length, pass: k.pass })).filter(x => x.saknas > 0);
  }
  function kostnad(U, plan) {
    const { P, S } = U._los; let summa = 0; const t = {};
    for (const [sid, pid] of Object.entries(plan)) if (pid) { summa += S[sid].kand.get(pid)?.[0] || 0; t[pid] = (t[pid] || 0) + S[sid].arbete; }
    for (const p of Object.values(P)) if (p.taxa) summa += p.taxa * Math.max(0, (t[p.id] || 0) - p.planerat);
    return summa;
  }
  function forklara(U, plan, maxPersoner = 12) {
    const { P, S } = U._los, per = {}, ut = {};
    for (const [sid, pid] of Object.entries(plan)) if (pid) (per[pid] ||= []).push(S[sid]);
    for (const [sid, pid] of Object.entries(plan)) {
      const s = S[sid]; if (pid || s.valfri || !U.meta[sid].i_period) continue;
      const rader = [], ute = Object.fromEntries(s.ute.map(u => [u.person, u.orsak]));
      for (const c of Object.keys(P).sort()) {
        if (!s.kand.has(c)) { if (ute[c]) rader.push({ person: c, regler: [{ kod: "BEHORIGHET", text: ute[c] }] }); continue; }
        if (!tillaten(P[c], s)) { rader.push({ person: c, regler: [{ kod: "FRANVARO", text: "frånvarande eller inte tillgänglig" }] }); continue; }
        const f = personfel(P[c], (per[c] || []).concat([s])).filter(x => !x.par || x.par.includes(sid)).map(x => {
          if (x.par) { const annat = x.par[0] === sid ? x.par[1] : x.par[0]; return { kod: x.kod, text: `${x.text} (${annat}${S[annat]?.last ? ", låst" : ""})`, pass: annat }; }
          return { kod: x.kod, text: x.text };
        });
        rader.push({ person: c, regler: f.length ? f : [{ kod: "BYTE", text: "inget direkt hinder; lättversionen prövar bara enkla byten – prova webbtjänsten för en bevisad lösning" }] });
      }
      ut[sid] = rader.slice(0, maxPersoner);
    }
    return ut;
  }

  // ---------------------------------------------------------------- fristående granskning, rast, kapacitet och konsekvenser
  function granskaPlan(U, plan) {
    if (typeof GRANSKNING === "undefined") return [];
    const t0 = dagnr(U.horisont[0]), dagar = dagnr(U.horisont[1]) - t0;
    const personal = U.personal.map(p => ({ id: p.id, grad: p.grad, dygnsdelar: p.dygnsdelar })).concat(U.vikarier.map(v => ({ id: v.id, grad: 1, dygnsdelar: v.dygnsdelar || ["morgon", "kvall"] })));
    const schema = Object.fromEntries(personal.map(p => [p.id, Array(dagar).fill(null)]));
    for (const [sid, pid] of Object.entries(plan)) {
      if (!pid) continue; const m = U.meta[sid], d = dagnr(m.datum) - t0; if (d < 0 || d >= dagar) continue;
      schema[pid][d] = { start: m.start.slice(11, 16), slut: m.slut.slice(11, 16), dygnsdel: m.dygnsdel, rast: m.rast, netto: m.netto, maltidsuppehall: m.dygnsdel === "natt" && !m.rast };
    }
    const g = GRANSKNING.kontrollera({ veckor: dagar / 7, cykliskt: false, personal, regler: U._los.indata.regler || {}, behov: {} }, { schema });
    return g.brott.filter(b => ["DYGNSVILA", "VECKOVILA", "RAST"].includes(b.regel));
  }
  function placeraRaster(U, plan, steg = 15) {
    const grans = U.rastregel?.grans || 300, ut = {}, lagda = {}, T0 = verklig(dagnr(U.horisont[0]) * 1440), mi = s => verklig(naiv(s)) - T0;
    const k = [];
    for (const [sid, pid] of Object.entries(plan)) { const m = U.meta[sid]; if (!pid || !m.i_period || !m.rast) continue;
      const a = mi(m.start), b = mi(m.slut), r = m.rast; k.push([Math.min(a + grans, b - r) - Math.max(a, b - r - grans), sid, a, b, r]); }
    k.sort((x, y) => x[0] - y[0] || (x[1] < y[1] ? -1 : 1));
    for (const [, sid, a, b, r] of k) {
      const m = U.meta[sid], tidigast = Math.max(a, b - r - grans), senast = Math.min(a + grans, b - r);
      if (tidigast > senast) { ut[sid] = null; continue; }
      const mitt = Math.floor((a + b - r) / 2), val = []; for (let t = tidigast; t <= senast; t += steg) val.push(t); if (!val.includes(senast)) val.push(senast);
      const nyckel = m.datum + "|" + m.dygnsdel, l = (lagda[nyckel] ||= []);
      const basta = val.reduce((bv, t) => { const v = [l.filter(([x, y]) => x < t + r && t < y).length, Math.abs(t - mitt)]; return !bv || v[0] < bv[1][0] || (v[0] === bv[1][0] && v[1] < bv[1][1]) ? [t, v] : bv; }, null)[0];
      l.push([basta, basta + r]);
      const s0 = naiv(m.start) - a;  // lokal minut för passets start minus verklig: lokal = verklig + s0 inom passet (utan sommartidsbyte mitt i rasten)
      const ls = basta + s0, n = Math.floor(ls / 1440);
      ut[sid] = { start: lokalIso(n, ls - n * 1440), slut: lokalIso(Math.floor((ls + r) / 1440), ls + r - Math.floor((ls + r) / 1440) * 1440) };
    }
    return ut;
  }
  function granskaRaster(U, plan, raster) {
    const grans = U.rastregel?.grans || 300, fel = [];
    for (const [sid, pid] of Object.entries(plan)) {
      const m = U.meta[sid]; if (!pid || !m.i_period) continue;
      const a = naiv(m.start), b = naiv(m.slut), r = raster?.[sid];
      const txt = `${m.datum} ${m.start.slice(11, 16)}–${m.slut.slice(11, 16)}`;
      if (!m.rast) { if (b - a > grans && m.dygnsdel !== "natt") fel.push({ regel: "RAST", niva: "lag", person: pid, text: `${txt}: över ${grans / 60} h utan rast.` }); continue; }
      if (!r) { fel.push({ regel: "RAST", niva: "lag", person: pid, text: `${txt}: rasten kan inte placeras.` }); continue; }
      const ra = naiv(r.start), rb = naiv(r.slut);
      if (ra < a || rb > b || rb - ra < m.rast || ra - a > grans || b - rb > grans) fel.push({ regel: "RAST", niva: "lag", person: pid, text: `${txt}: rasten ${r.start.slice(11, 16)}–${r.slut.slice(11, 16)} ger arbete över ${grans / 60} h i följd.` });
    }
    return fel;
  }
  function fore(U) { return Object.fromEntries(Object.entries(U.meta).map(([sid, m]) => [sid, m.franvaro ? null : m.grund])); }
  function kapacitet(U, plan) {
    const n = {};
    for (const [sid, pid] of Object.entries(plan)) { const m = U.meta[sid]; if (pid && m.i_period && DELAR.includes(m.dygnsdel)) n[m.datum + "|" + m.dygnsdel] = (n[m.datum + "|" + m.dygnsdel] || 0) + 1; }
    return Object.entries(U.behov).sort().map(([k, b]) => { const [ds, del] = k.split("|"); const x = n[k] || 0;
      return { datum: ds, dygnsdel: del, helg: veckodag(dagnr(ds)) >= 5, veckodag: DAGNAMN[veckodag(dagnr(ds))], behov: b.behov, ordinarie_behov: b.ordinarie, bemannade: x, diff: x - b.behov }; });
  }
  function sammanfattaKap(rader) {
    const ut = {};
    for (const [g, f] of [["dag", r => r.dygnsdel === "morgon" && !r.helg], ["kvall", r => r.dygnsdel === "kvall" && !r.helg], ["natt", r => r.dygnsdel === "natt" && !r.helg], ["helg", r => r.helg]]) {
      const v = rader.filter(f); ut[g] = { under: v.reduce((s, r) => s + Math.max(0, -r.diff), 0), over: v.reduce((s, r) => s + Math.max(0, r.diff), 0), behov: v.reduce((s, r) => s + r.behov, 0) };
    }
    return ut;
  }
  function konsekvenser(U, f, e, r = null) {
    const meta = U.meta, inst = U.installningar, period = Object.keys(meta).filter(s => meta[s].i_period), vik = new Set(U.vikarier.map(v => v.id));
    const grad = Object.fromEntries(U.personal.map(p => [p.id, Number(p.grad)])), tkp = U._los.tkPerson, tk = Number(inst.timkostnad_kr);
    const tid = plan => { const t = {}; for (const [s, p] of Object.entries(plan)) if (p) t[p] = (t[p] || 0) + meta[s].netto; return t; };
    const vak = plan => period.filter(s => plan[s] == null && !meta[s].valfri);
    const te = tid(e), planerat = {};
    for (const m of Object.values(meta)) { const o = m.grundschema_person !== undefined ? m.grundschema_person : m.grund; if (o) planerat[o] = (planerat[o] || 0) + m.netto; }
    const andrade = period.filter(s => e[s] !== f[s]);
    const berorda = [...new Set(andrade.flatMap(s => [e[s], f[s]]).filter(Boolean))].sort();
    let mertid = Object.fromEntries(Object.entries(te).filter(([p, t]) => !vik.has(p) && t > (planerat[p] || 0)).map(([p, t]) => [p, t - (planerat[p] || 0)]));
    let saldo = null;
    if (U.saldo) {  // periodomplanering: ingen mertid eller övertid; skillnaden mot basen blir saldo
      mertid = {};
      const arb = {}; for (const [s, p] of Object.entries(e)) if (p && meta[s].i_period) arb[p] = (arb[p] || 0) + meta[s].netto;
      saldo = Object.fromEntries(Object.entries(U.saldo).map(([pid, x]) => [pid, { ingaende: x.ingaende, andring: (arb[pid] || 0) - x.bas_minuter,
        utgaende: x.ingaende + (arb[pid] || 0) - x.bas_minuter, arbetat: arb[pid] || 0, bas: x.bas_minuter, semester_utbildning: x.arbetstid_minuter }]));
    }
    const krMertid = Object.entries(mertid).reduce((s, [p, m]) => s + m / 60 * (tkp[p] || tk) * ((grad[p] ?? 1) >= 0.999 ? inst.overtidsfaktor : inst.mertidsfaktor), 0);
    const vikMin = period.filter(s => vik.has(e[s])).reduce((s, x) => s + meta[x].netto, 0);
    const krVik = period.filter(s => vik.has(e[s])).reduce((s, x) => s + meta[x].netto / 60 * (tkp[e[x]] || tk) * inst.vikariefaktor, 0);
    const krOb = andrade.filter(s => e[s] && e[s] !== meta[s].grund && (!saldo || vik.has(e[s]))).reduce((t, s) => t + (meta[s].ob_kr || 0), 0);
    const helgExtra = andrade.filter(s => meta[s].helg && e[s] && e[s] !== meta[s].grund).length;
    const S = U._los.S;
    let kortast = null;
    for (const pid of berorda) { const t = Object.entries(e).filter(([, p]) => p === pid).map(([s]) => [S[s].a, S[s].b]).sort((x, y) => x[0] - y[0]);
      for (let i = 1; i < t.length; i++) kortast = kortast == null ? t[i][0] - t[i - 1][1] : Math.min(kortast, t[i][0] - t[i - 1][1]); }
    let refKvar = null;
    for (const [pid, l] of Object.entries(U.referens || {})) for (const x of l) {
      const arb = Object.entries(e).filter(([s, q]) => q === pid && meta[s].datum >= x.fran && meta[s].datum <= x.till).reduce((t, [s]) => t + meta[s].netto, 0);
      const kvar = x.typ === "ar" ? x.kvar_minuter - Math.max(0, arb - x.planerat_i_horisont) : x.kvar_minuter - arb;
      if (!refKvar || kvar < refKvar[0]) refKvar = [kvar, pid, x.typ];
    }
    const bemannade = period.filter(s => e[s] && !meta[s].valfri), ordinarie = bemannade.filter(s => e[s] === meta[s].grund);
    const nyaDel = andrade.filter(s => e[s] && !vik.has(e[s]) && !Object.values(meta).some(m => m.grund === e[s] && m.dygnsdel === meta[s].dygnsdel)).length;
    const behovPass = period.filter(s => !meta[s].valfri).length;
    const ut = {
      behov: { vakanser_fore: vak(f).length, vakanser: vak(e).length, tackta: vak(f).length - vak(e).length,
        tackningsgrad: Math.round(1000 * (1 - vak(e).length / Math.max(1, behovPass))) / 10,
        kompetensbrist: (r?.kompetensbrist || []).reduce((s, k) => s + k.saknas, 0), kapacitet: sammanfattaKap(kapacitet(U, e)) },
      arbetsmiljo: { andrade_pass: andrade.length, berorda_personer: berorda.length, mertid_personer: Object.keys(mertid).length,
        max_mertid_h: Math.round(Math.max(0, ...Object.values(mertid)) / 6) / 10, kortaste_vila_h: kortast == null ? null : Math.round(kortast / 6) / 10,
        extra_helgpass: helgExtra, pass_pa_ovan_dygnsdel: nyaDel,
        referens_minsta_kvar_h: refKvar ? Math.round(refKvar[0] / 6) / 10 : null, referens_typ: refKvar ? refKvar[2] : null },
      ekonomi: { mertid_h: Math.round(Object.values(mertid).reduce((s, x) => s + x, 0) / 6) / 10, vikarie_h: Math.round(vikMin / 6) / 10,
        ob_kr: Math.round(krOb), ob_prognos: !!U.ob?.prognos, merkostnad_kr: Math.round(krMertid + krVik + krOb), timkostnad_kr: tk,
        individuell_timkostnad: Object.values(tkp).some(v => v !== tk), schablon: !U._los.indata.timkostnad_kr },
      kvalitet: { ordinarie_andel: Math.round(1000 * ordinarie.length / Math.max(1, bemannade.length)) / 10,
        vikariepass: period.filter(s => vik.has(e[s])).length, kontinuitetspoang: r?.kontinuitetspoang ?? null },
    };
    if (saldo) { ut.saldo = saldo; ut.saldo_max_h = Math.round(Math.max(0, ...Object.values(saldo).map(x => Math.abs(x.utgaende))) / 6) / 10; }
    return ut;
  }

  // ---------------------------------------------------------------- optimera alla profiler
  function optimera(U, profiler = ["stabilitet", "ekonomi", "kontinuitet", "balanserad"], sekunder = 2, vikter = null) {
    const f = fore(U), brottFore = granskaPlan(U, f).concat(granskaRaster(U, f, placeraRaster(U, f)));
    const foreText = new Set(brottFore.map(b => b.person + "|" + b.text));
    const ut = { fore: { plan: f, kapacitet: kapacitet(U, f), raster: placeraRaster(U, f), konsekvenser: konsekvenser(U, f, f), kontroll: kontrollera(U, f) }, alternativ: {}, avvagning: null };
    const S = U._los.S;
    for (const profil of profiler) {
      const { plan, sekunder: sek } = los(U, profil, sekunder, profil === "balanserad" ? vikter : null);
      const fel = kontrollera(U, plan);
      const r = { profil, profiltext: PROFILTEXT[profil], steg: [{ mal: "heuristik", status: "FEASIBLE" }], forslag: plan, sekunder: sek, kraver_godkannande: true };
      if (fel.length) Object.assign(r, { status: "VALIDERINGSFEL", fel });
      else {
        const vakanser = Object.keys(plan).filter(s => plan[s] == null && !S[s].valfri);
        Object.assign(r, { status: "FEASIBLE", optimalitet: "genomforbar", heuristik: true,
          andringar: Object.keys(plan).filter(s => plan[s] !== S[s].grund).map(s => ({ pass: s, fore: S[s].grund, efter: plan[s], fore_plan: f[s] })),
          vakanser, overtaliga_vakanta: Object.keys(plan).filter(s => plan[s] == null && S[s].valfri),
          kostnad_ore: kostnad(U, plan), kontinuitetspoang: Object.entries(plan).reduce((t, [s, p]) => t + (p ? S[s].kand.get(p)?.[1] || 0 : 0), 0),
          kompetensbrist: kompetensbrist(U, plan), blockerande: forklara(U, plan) });
        r.raster = placeraRaster(U, plan);
        r.regelkontroll = granskaPlan(U, plan).concat(granskaRaster(U, plan, r.raster)).filter(b => !foreText.has(b.person + "|" + b.text));
        r.konsekvenser = konsekvenser(U, f, plan, r);
        r.kapacitet = kapacitet(U, plan);
        r.andrade_mot_fore = Object.keys(plan).filter(s => plan[s] !== f[s] && U.meta[s].i_period);
        if (r.regelkontroll.length) r.status = "VALIDERINGSFEL";
      }
      ut.alternativ[profil] = r;
    }
    return ut;
  }
  function vy(U) { const { _los, ...rest } = U; return rest; }
  function valdPlan(utfall, vald) {
    if (vald?.punkt != null) return utfall.avvagning?.punkter?.[vald.punkt]?.forslag || null;
    return utfall.alternativ?.[vald?.profil || "stabilitet"]?.forslag || null;
  }

  return { bygg, optimera, fore, kapacitet, konsekvenser, placeraRaster, granskaRaster, granskaPlan, kontrollera, vy, valdPlan, faktiskExtra,
    daterade, Fel, STANDARD, MAX_DAGAR, verklig, naiv, sommartid };
})();
if (typeof module !== "undefined") module.exports = OMPL;
