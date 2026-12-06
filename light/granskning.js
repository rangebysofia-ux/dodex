// Fristående granskning av ett färdigt schema, översatt från schemamotor/validate.py.
// Delar ingen kod med light/motor.js, så att den kan fånga fel i motorn.
"use strict";

const GRANSKNING = (() => {
  const DAGNAMN = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"];
  const DYGN = 1440;
  const STANDARD = {
    dygnsvila_minuter: 660, veckovila_minuter: 2160, dygnsbryt: "auto", dygnsbryt_natt: "auto", veckobryt: "mån 00:00",
    rast_grans_minuter: 300, rast_minuter: 30, pass_per_vecka: 4.75, morgon_start: "07:00",
    kvall_slut: "22:00", kant_fran: "12:00", kant_till: "18:00", block_min: 2, block_max: 5,
    block_rekommenderat: 4, natt_max_i_rad: 3, natt_vila_mellan_block_minuter: 2880, morgon_starter: [], kvall_max_i_rad: 3, kvall_i_rad_typ: "mjuk", helg_start: "fre 22:00", helg_slut: "mån 06:00", hel_helg: true,
    helgfrekvens: "2/4", ingen_fredagskvall_fore_ledig_helg: true, tolerans_minuter: 60, min_passlangd_minuter: 300, spridning_kvallar: "mjuk", spridning_tolerans: 1, jamn_bemanning: "mjuk",
  };
  const NIVA = { JOUR: "avtal", TEAM: "verksamhet", KOMPETENS: "verksamhet", STARTTID: "verksamhet", DYGNSVILA: "avtal", VECKOVILA: "avtal", RAST: "lag", ANTAL_PASS: "kontrakt", TID: "kontrakt",
    HELG: "lokal regel", BLOCK_MIN: "lokal regel", BLOCK_MAX: "lokal regel", NATT_I_RAD: "lokal regel", NATT_VILA: "lokal regel", KVALL_I_RAD: "lokal regel", PASSFONSTER: "princip",
    BLOCK_REKOMMENDERAT: "princip", BEHOV: "verksamhet", SPRIDNING: "princip" , JAMN_BEMANNING: "princip", AKTIVITET: "verksamhet" };

  const tid = s => { const [h, m] = s.trim().split(":").map(Number); return h * 60 + m; };
  const klocka = m => { m = ((m % DYGN) + DYGN) % DYGN; return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
  const veckotid = s => { const [d, k] = s.split(" "); return DAGNAMN.indexOf(d) * DYGN + tid(k); };
  // dygnsdelen ett pass räknas i för behovet: jourpassets första halva är kväll och andra halva morgon
  const behovsdel = p => (p.jourdel === 1 ? "kvall" : p.jourdel === 2 ? "morgon" : p.dygnsdel);
  const dagText = d => `vecka ${Math.floor(d / 7) + 1} ${DAGNAMN[d % 7]}`;
  const h = m => (m / 60).toFixed(1).replace(".", ",");

  function langstaLucka(iv, a, b) {
    const k = iv.filter(([s, e]) => e > a && s < b).map(([s, e]) => [Math.max(s, a), Math.min(e, b)]).sort((x, y) => x[0] - y[0]);
    let langst = 0, pos = a;
    for (const [s, e] of k) { langst = Math.max(langst, s - pos); pos = Math.max(pos, e); }
    return Math.max(langst, b - pos);
  }

  function foreslaDygnsbryt(alla, r) {
    const fran = tid(r.kant_fran), till = tid(r.kant_till), granser = new Map();
    for (const lista of Object.values(alla)) for (const [, s, e, p] of lista) {
      if (p.dygnsdel === "natt") continue;
      for (const g of [s % DYGN, e % DYGN]) if (g >= fran && g <= till) granser.set(g, (granser.get(g) || 0) + 1);
    }
    if (!granser.size) return tid(r.morgon_start) + 480;
    let tot = 0, n = 0; granser.forEach((c, g) => { tot += g * c; n += c; });
    const snitt = tot / n;
    let bast = fran, nyckel = [-1, 0];
    for (let t = fran; t <= till; t += 15) {
      let v = 0; granser.forEach((c, g) => { if (Math.abs(g - t) <= 30) v += c; });
      const k = [v, -Math.abs(t - snitt)];
      if (k[0] > nyckel[0] || (k[0] === nyckel[0] && k[1] > nyckel[1])) { nyckel = k; bast = t; }
    }
    return bast;
  }

  // dagindex för en aktivitet: dagindex, eller dagar och veckor (alla, jämna, udda eller en lista)
  function aktivitetsdagar(a, W, startIso) {
    if (Array.isArray(a.dagindex)) return [...new Set(a.dagindex.map(d => ((d % (W * 7)) + W * 7) % (W * 7)))].sort((x, y) => x - y);
    const dagar = a.dagar && a.dagar.length ? a.dagar : DAGNAMN, vv = a.veckor || "alla", ut = new Set();
    for (let w = 0; w < W; w++) {
      const nr = startIso ? startIso + w : w + 1;
      if (vv === "alla" || (vv === "jämna" && nr % 2 === 0) || (vv === "udda" && nr % 2 === 1) || (Array.isArray(vv) && vv.includes(w + 1)))
        dagar.forEach(x => ut.add(w * 7 + DAGNAMN.indexOf(x)));
    }
    return [...ut].sort((x, y) => x - y);
  }

  // Följer mönstret av arbetade helger personens helgfrekvens? Tom lista om det gör det.
  function helgFel(helger, frek, W, cyk) {
    const antal = helger.filter(Boolean).length;
    if (frek === "2/4") {
      for (let w = 0; w < (cyk ? W : W - 1); w++) if (helger[w] === helger[(w + 1) % W]) return ["Helgerna växlar inte varannan: " + helger.map(x => x ? "J" : "L").join("") + "."];
    } else if (frek === "alla" && antal !== W) return [`Ska arbeta alla helger, arbetar ${antal} av ${W}.`];
    else if (frek === "ingen" && antal) return [`Ska inte arbeta helg, arbetar ${antal}.`];
    else if (frek === "1/4" || frek === "3/4") {
      const [t, n] = frek.split("/").map(Number);
      if (antal !== Math.round(W * t / n)) return [`Helgfrekvens ${frek} ger ${W * t / n} helger, arbetar ${antal}.`];
    }
    return [];
  }

  function kontrollera(indata, dok) {
    const r = { ...STANDARD, ...(indata.regler || {}) };
    r.dygnsvila_minuter = Math.max(660, r.dygnsvila_minuter);  // 11 h kan inte låsas upp (AB 25 § 13 mom. 8; verksamhetens beslut)
    const W = indata.veckor, N = W * 7, L = N * DYGN, cyk = indata.cykliskt !== false;
    const schema = dok.schema || dok;
    const fel = [], varn = [];
    const brott = (regel, pid, text, hard = true) => (hard ? fel : varn).push({ regel, niva: NIVA[regel] || "", person: pid, text });
    const alla = {};
    for (const [pid, dagar] of Object.entries(schema)) {
      alla[pid] = [];
      dagar.forEach((p, d) => {
        if (!p) return;
        const s = tid(p.start); let e = tid(p.slut); if (e <= s) e += DYGN;
        alla[pid].push([d, d * DYGN + s, d * DYGN + e, p]);
      });
    }
    const dbDag = r.dygnsbryt === "auto" ? foreslaDygnsbryt(alla, r) : tid(r.dygnsbryt);
    const vb = veckotid(r.veckobryt);
    const personer = Object.fromEntries((indata.personal || []).map(p => [p.id, p]));
    // ordningen bland dag- och kvällspersonal utan angivet antal pass (för perioder som inte går jämnt ut)
    const vaxel = Object.fromEntries((indata.personal || []).filter(p => p.antal_pass == null && !(p.dygnsdelar && p.dygnsdelar.length === 1 && p.dygnsdelar[0] === "natt")).map((p, i) => [p.id, i]));

    for (const [pid, lista] of Object.entries(alla)) {
      let iv = lista.map(([, s, e]) => [s, e]);
      if (cyk) iv = iv.concat(iv.map(([s, e]) => [s - L, e - L]), iv.map(([s, e]) => [s + L, e + L]));
      const pers = personer[pid] || {};
      const natt = JSON.stringify(pers.dygnsdelar) === '["natt"]';
      let db = dbDag;
      if (pers.dygnsbryt) db = tid(pers.dygnsbryt);
      else if (natt && r.dygnsbryt_natt && r.dygnsbryt_natt !== "auto") db = tid(r.dygnsbryt_natt);
      else if (natt && lista.length) {
        const c = new Map(); lista.forEach(([, , e]) => c.set(e % DYGN, (c.get(e % DYGN) || 0) + 1));
        db = [...c.entries()].sort((a, b) => b[1] - a[1])[0][0];
      }
      const sort = lista.slice().sort((a, b) => a[1] - b[1]);
      const par = sort.slice(1).map((v, i) => [sort[i], v]);
      if (cyk && sort.length > 1) par.push([sort.at(-1), [sort[0][0] + N, sort[0][1] + L, sort[0][2] + L, sort[0][3]]]);
      for (const [[d1, , e1, p1], [d2, s2, , p2]] of par) {
        if (p1 && p1.jourdel === 1 && p2 && p2.jourdel === 2 && s2 === e1) continue;  // jourpassets två halvor
        if (s2 < e1) brott("DYGNSVILA", pid, `Pass överlappar (${dagText(d1)} och ${dagText(d2 % N)}).`);
        else if (s2 - e1 < r.dygnsvila_minuter) brott("DYGNSVILA", pid, `Bara ${h(s2 - e1)} h vila mellan passet ${dagText(d1)} och passet ${dagText(d2 % N)}.`);
      }
      // nattpersonal: vila mellan två nattblock (lokal regel)
      if (natt && r.natt_vila_mellan_block_minuter)
        for (const [[d1, , e1], [d2, s2]] of par)
          if (d2 - d1 >= 2 && s2 - e1 < r.natt_vila_mellan_block_minuter)
            brott("NATT_VILA", pid, `Bara ${h(s2 - e1)} h vila mellan nattblocken (${dagText(d1)} och ${dagText(d2 % N)}); minst ${r.natt_vila_mellan_block_minuter / 60} h eftersträvas.`, false);
      let jspann = lista.filter(([, , , p]) => p.jourdel === 1).map(([, s]) => [s, s + 20 * 60]);
      if (cyk) jspann = jspann.concat(jspann.map(([s, e]) => [s - L, e - L]), jspann.map(([s, e]) => [s + L, e + L]));
      for (let d = 0; d < (cyk ? N : N - 1); d++) {
        const a = d * DYGN + db;
        if (jspann.some(([s, e]) => s < a + DYGN && e > a)) continue;  // undantaget gäller perioder med jourpass
        if (langstaLucka(iv, a, a + DYGN) < r.dygnsvila_minuter) brott("DYGNSVILA", pid, `Ingen sammanhängande dygnsvila på 11 h i perioden från ${dagText(d)} kl ${klocka(db)}.`);
      }
      // jourpass (Bilaga J, AB 25 § 13 mom. 5): två halvor, dag d till midnatt och dag d+1 från midnatt, som räknas som ett
      // pass. Hela passet högst 20 timmar, och vilan efteråt minst lika lång som passet.
      sort.forEach(([d, s, e, p]) => {
        if (p.jourdel === 2 && !lista.some(([dd, , , q]) => q.jourdel === 1 && (dd === d - 1 || (cyk && dd === (d - 1 + N) % N))))
          brott("JOUR", pid, `${dagText(d)}: andra halvan av ett jourpass utan första halvan dagen före.`);
        if (p.jourdel !== 1) return;
        if (!indata.jour) brott("JOUR", pid, `${dagText(d)}: jourpass i schemat, men enheten har ingen jour.`);
        const andra = lista.find(([dd, , , q]) => q.jourdel === 2 && (dd === d + 1 || (cyk && dd === (d + 1) % N)));
        if (!andra) { brott("JOUR", pid, `${dagText(d)}: jourpasset fortsätter inte dagen efter.`); return; }
        const forsk = andra[0] < d ? L : 0, slut = andra[2] + forsk;
        if (andra[1] + forsk !== e) brott("JOUR", pid, `${dagText(d)}: jourpassets halvor hänger inte ihop.`);
        const span = slut - s;
        if (span > 20 * 60) brott("JOUR", pid, `${dagText(d)}: jourpasset är ${h(span)} h (högst 20 h).`);
        const efter = lista.map(([, ss]) => ss).concat(cyk ? lista.map(([, ss]) => ss + L) : []).filter(x => x >= slut);
        if (efter.length && Math.min(...efter) - slut < span) brott("JOUR", pid, `${dagText(d)}: bara ${h(Math.min(...efter) - slut)} h vila efter jourpasset; minst lika lång som passet (${h(span)} h).`);
      });
      const ivV = iv;
      for (let w = 0; w < (cyk ? W : W - 1); w++) {
        const a = w * 7 * DYGN + vb, l = langstaLucka(ivV, a, a + 7 * DYGN);
        if (l < r.veckovila_minuter) brott("VECKOVILA", pid, `Längsta vila vecka ${w + 1} är ${h(l)} h (minst 36 h).`);
      }
      const arbetstider = [];
      for (const [d, s, e, p] of lista) {
        let paPlats = e - s, rast = p.rast || 0, jourArb = 0;
        if (p.jour) {  // jourtiden: bara en andel är arbetstid, och den är inte arbete som kräver rast
          const jl = ((tid(p.jour.slut) - tid(p.jour.start)) % DYGN + DYGN) % DYGN;
          paPlats -= jl; jourArb = Math.round(jl * ((indata.jour || {}).andel_arbetstid ?? 0.5));
        }
        const arb = (p.maltidsuppehall ? paPlats : paPlats - rast) + jourArb;
        arbetstider.push(arb);
        if (!p.maltidsuppehall && paPlats - rast > r.rast_grans_minuter) {
          if (rast < r.rast_minuter) brott("RAST", pid, `${dagText(d)} ${p.start}–${p.slut}: över 5 h arbete utan rast.`);
          else if (paPlats - rast > 2 * r.rast_grans_minuter) brott("RAST", pid, `${dagText(d)} ${p.start}–${p.slut}: rasten kan inte placeras så att ingen del blir över 5 h.`);
        }
        const starter = new Set([tid(r.morgon_start), ...(r.morgon_starter || []).map(tid), ...(((indata.starttider || {}).morgon) || []).map(x => tid(x.tid))]);
        if (p.dygnsdel === "morgon" && (!starter.has(s % DYGN) || e % DYGN < tid(r.kant_fran) || e % DYGN > tid(r.kant_till)))
          brott("PASSFONSTER", pid, `${dagText(d)}: morgonpass ${p.start}–${p.slut} följer inte fönstret.`);
        const slutar = new Set([tid(r.kvall_slut), ...(((indata.starttider || {}).kvall) || []).map(x => tid(x.tid))]);  // docs/starttider.md
        if (p.dygnsdel === "kvall" && (!slutar.has(e % DYGN) || s % DYGN < tid(r.kant_fran) || s % DYGN > tid(r.kant_till)))
          brott("PASSFONSTER", pid, `${dagText(d)}: kvällspass ${p.start}–${p.slut} följer inte fönstret.`);
      }
      const work = Array(N).fill(0); lista.forEach(([d]) => (work[d] = 1));
      for (let d = cyk ? 0 : 1; d < (cyk ? N : N - 1); d++)
        if (work[d] && !work[(d - 1 + N) % N] && !work[(d + 1) % N]) brott("BLOCK_MIN", pid, `Enstaka arbetsdag ${dagText(d)}.`);
      const grupper = [["BLOCK_MAX", r.block_max, true]];
      if (natt && r.natt_max_i_rad) grupper.push(["NATT_I_RAD", r.natt_max_i_rad, true]);
      for (const [regel, grans, hard] of [...grupper, ["BLOCK_REKOMMENDERAT", r.block_rekommenderat, false]]) {
        for (let d = 0; d < (cyk ? N : N - grans); d++) {
          let alla_ = true; for (let k = 0; k <= grans; k++) if (!work[(d + k) % N]) { alla_ = false; break; }
          if (alla_ && (!work[(d - 1 + N) % N] || (!cyk && d === 0))) {
            let langd = grans + 1; while (langd < N && work[(d + langd) % N]) langd++;
            brott(regel, pid, `${langd} ${regel === "NATT_I_RAD" ? "nätter i rad" : "arbetsdagar i följd"} från ${dagText(d)} (gräns ${grans}).`, hard);
          }
        }
      }
      // högst kvall_max_i_rad kvällar i rad (lokal regel, mjuk)
      if (r.kvall_max_i_rad) {
        const km = r.kvall_max_i_rad, kv = Array(N).fill(0);
        lista.forEach(([d, , , p]) => { if (p.dygnsdel === "kvall") kv[d] = 1; });
        for (let d = 0; d < (cyk ? N : N - km); d++) {
          let alla_ = true; for (let k = 0; k <= km; k++) if (!kv[(d + k) % N]) { alla_ = false; break; }
          if (alla_ && (!kv[(d - 1 + N) % N] || (!cyk && d === 0))) {
            let l = km + 1; while (l < N && kv[(d + l) % N]) l++;
            const hardKv = r.kvall_i_rad_typ === "hard";
            brott("KVALL_I_RAD", pid, `${l} kvällar i rad från ${dagText(d)} (${hardKv ? "högst" : "helst högst"} ${km}).`, hardKv);
          }
        }
      }
      const hs = veckotid(r.helg_start), he = veckotid(r.helg_slut);
      const frek = pers.helgfrekvens || r.helgfrekvens, extraMax = Math.floor(Number(pers.extra_helgpass) || 0);
      let helger = [];
      const typ = [];  // "hel" (arbetar helgen), "enkel" (bara lördag eller söndag), "ledig"
      for (let w = 0; w < W; w++) {
        const a = w * 7 * DYGN + hs, b = (w + 1) * 7 * DYGN + he;
        const jobbar = iv.some(([s, e]) => e > a && s < b);
        const lor = work[w * 7 + 5], son = work[w * 7 + 6];
        const ovrigt = lista.some(([d, s, e]) => d !== w * 7 + 5 && d !== w * 7 + 6 && (cyk ? [0, L, -L] : [0]).some(k => e + k > a && s + k < b));
        typ.push(!jobbar ? "ledig" : lor !== son && !ovrigt ? "enkel" : lor && son && !ovrigt ? "dubbel" : "hel");
        helger.push(jobbar);
      }
      let extraVeckor = [];
      if (extraMax) {
        // extra helgpass (undantag per person): lördag, söndag eller båda en ledig helg räknas inte som arbetad helg
        // om det går ihop med helgfrekvensen (beslut 38). Så få extra pass som möjligt.
        const kand = typ.map((t, w) => t === "enkel" || t === "dubbel" ? w : -1).filter(w => w >= 0);
        const passI = w => typ[w] === "enkel" ? 1 : 2;
        const val = kand.length > 12 ? [new Set(kand.filter(w => typ[w] === "enkel"))]
          : Array.from({ length: 1 << kand.length }, (_, m) => new Set(kand.filter((_, i) => m >> i & 1)));
        const vikt = e => [...e].reduce((s, w) => s + passI(w), 0) * 100 + e.size;
        val.sort((a, b) => vikt(a) - vikt(b));
        let hittad = null;
        for (const ex of val) {
          const m = typ.map((t, w) => t !== "ledig" && !ex.has(w));
          if (!helgFel(m, frek, W, cyk).length) { hittad = [ex, m]; break; }
        }
        if (hittad) { extraVeckor = [...hittad[0]].sort((a, b) => a - b); helger = hittad[1]; }
        else { extraVeckor = r.hel_helg ? kand.filter(w => typ[w] === "enkel") : []; helger = typ.map((t, w) => t !== "ledig" && !extraVeckor.includes(w)); }
        const antalExtra = extraVeckor.reduce((s, w) => s + passI(w), 0);
        if (antalExtra > extraMax) brott("HELG", pid, `${antalExtra} extra helgpass (veckor ${extraVeckor.map(w => w + 1).join(", ")}), fler än personens ${extraMax}.`);
      }
      for (let w = 0; w < W; w++) {
        if (extraVeckor.includes(w)) continue;
        if (helger[w] && r.hel_helg && !(work[w * 7 + 5] && work[w * 7 + 6])) brott("HELG", pid, `Arbetar helgen vecka ${w + 1} men inte både lördag och söndag.`);
      }
      for (let w = 0; w < W; w++) if (!helger[w] && r.ingen_fredagskvall_fore_ledig_helg)
        for (const [d, , , p] of lista) if (d === w * 7 + 4 && (p.dygnsdel === "kvall" || p.dygnsdel === "natt")) brott("HELG", pid, `Kvällspass fredag vecka ${w + 1} före ledig helg.`);
      for (const text of helgFel(helger, frek, W, cyk)) brott("HELG", pid, text);
      const heltid = pers.heltid_minuter_per_vecka || (natt ? indata.heltid_natt_minuter_per_vecka || 2060 : indata.heltid_minuter_per_vecka || 2220);
      const malMin = Math.round(heltid * (pers.grad ?? 1) * W);
      let mal = pers.antal_pass;
      if (Array.isArray(mal)) mal = mal.reduce((a, b) => a + b, 0);
      if (mal == null && !natt) {
        const x = r.pass_per_vecka * W;  // växelvis nedåt och uppåt när det inte går jämnt ut
        mal = Math.abs(x - Math.round(x)) < 1e-9 ? Math.round(x) : (vaxel[pid] % 2 === 0 ? Math.floor(x) : Math.ceil(x));
        if (r.min_passlangd_minuter && malMin / mal < r.min_passlangd_minuter) mal = Math.max(1, Math.floor(malMin / r.min_passlangd_minuter));
      }
      const faktiskt = work.reduce((a, b) => a + b, 0) - lista.filter(([, , , p]) => p.jourdel === 2).length;  // jourpass = ett pass
      if (mal != null && faktiskt !== mal) brott("ANTAL_PASS", pid, `${faktiskt} pass, ska vara ${mal}.`);
      const delar = pers.dygnsdelar || ["morgon", "kvall"];
      if (r.spridning_kvallar !== "av" && delar.includes("morgon") && delar.includes("kvall") && W >= 2) {
        const ensidiga = [];
        for (let w = 0; w < W; w++) {
          const typer = lista.filter(([d]) => d >= w * 7 && d < w * 7 + 7).map(([, , , p]) => p.dygnsdel);
          if (typer.length && (!typer.includes("kvall") || !typer.includes("morgon"))) ensidiga.push(`v${w + 1} (${typer.includes("morgon") ? "bara morgon" : "bara kväll"})`);
        }
        if (ensidiga.length) brott("SPRIDNING", pid, `Veckor utan blandning av morgon och kväll: ${ensidiga.join(", ")}.`, false);
      }
      let tol = pers.tolerans_minuter;
      if (tol == null) { tol = r.tolerans_minuter; if (natt && arbetstider.length) tol = Math.max(tol, Math.ceil(Math.min(...arbetstider) / 2)); }
      const arb = arbetstider.reduce((a, b) => a + b, 0);
      if (Math.abs(arb - malMin) > tol) brott("TID", pid, `Arbetstid ${h(arb)} h, kontrakterat ${h(malMin)} h (tolerans ${tol} min).`);
    }

    // aktiviteter (verksamhet): den som deltar ska arbeta hela aktivitetstiden
    const akt = Object.fromEntries((indata.aktiviteter || []).map(a => [a.id, a]));
    const deltar = new Map();  // "id|dag" -> [person]
    const borta = [];          // [start, slut] för deltagare som är borta från golvet
    for (const [pid, lista] of Object.entries(alla)) for (const [d, s, e, p] of lista) for (const x of p.aktiviteter || []) {
      const a = akt[x.id];
      if (!a) { brott("AKTIVITET", pid, `${dagText(d)}: aktiviteten ${x.id} finns inte i indata.`); continue; }
      const namn = a.namn || a.id;
      let a0 = d * DYGN + tid(a.start); if (a0 < s) a0 += DYGN;
      const a1 = a0 - tid(a.start) + tid(a.slut), dag = Math.floor(a0 / DYGN) % N;
      if (!(s <= a0 && a1 <= e)) { brott("AKTIVITET", pid, `${dagText(dag)}: deltar i ${namn} ${a.start}–${a.slut} men passet är ${p.start}–${p.slut}. Den som deltar ska arbeta hela tiden.`); continue; }
      if (!aktivitetsdagar(a, W, indata.start_iso_vecka).includes(dag)) { brott("AKTIVITET", pid, `${dagText(dag)}: ${namn} ligger inte på den dagen.`); continue; }
      const k = a.id + "|" + dag;
      if (!deltar.has(k)) deltar.set(k, []);
      if (deltar.get(k).includes(pid)) { brott("AKTIVITET", pid, `${dagText(dag)}: deltar två gånger i ${namn}.`); continue; }
      deltar.get(k).push(pid);
      if (a.fran_golvet !== false) borta.push([a0, a1]);
    }
    for (const a of Object.values(akt)) {
      const namn = a.namn || a.id, dagar = aktivitetsdagar(a, W, indata.start_iso_vecka);
      let grupp;
      if (a.deltagare && a.deltagare.length) grupp = a.deltagare.slice();
      else {
        const f = { morgon: [tid(r.morgon_start), tid(r.kant_till)], kvall: [tid(r.kant_fran), tid(r.kvall_slut)] };
        const np = (indata.nattpass && indata.nattpass[0]) || { start: "21:45", slut: "06:45" };
        const ns = tid(np.start), ne = tid(np.slut); f.natt = [ns, ne <= ns ? ne + DYGN : ne];
        const a0 = tid(a.start), a1 = tid(a.slut);
        const ryms = del => { const [f0, f1] = f[del]; return (f0 <= a0 && a1 <= f1) || (f0 <= a0 + DYGN && a1 + DYGN <= f1); };
        grupp = (indata.personal || []).filter(q => (q.dygnsdelar || ["morgon", "kvall"]).some(ryms)).map(q => q.id);
      }
      const G = grupp.length;
      const fast = a.antal ? a.antal : a.andel ? Math.ceil(a.andel * G - 1e-9) : a.varje_person && dagar.length ? null : G;
      const tot = G * (a.varje_person || 0), sorterade = [...dagar].sort((x, y) => x - y);
      for (const d of dagar) {
        // varje_person: platserna fördelas jämnt, de första tillfällena får en extra när det inte går jämnt ut
        const i = sorterade.indexOf(d), beh = fast !== null ? fast : Math.floor(tot / dagar.length) + (i < tot % dagar.length ? 1 : 0);
        const n = (deltar.get(a.id + "|" + d) || []).length;
        if (n < beh) brott("AKTIVITET", null, `${dagText(d)} ${a.start}–${a.slut}: ${n} deltar i ${namn}, behov ${beh}.`, !!a.krav);
      }
      if (a.deltagare && a.deltagare.length) {
        const utanfor = new Set();
        deltar.forEach((l, k) => { if (k.startsWith(a.id + "|")) l.forEach(q => { if (!grupp.includes(q)) utanfor.add(q); }); });
        if (utanfor.size) brott("AKTIVITET", null, `${namn}: ${[...utanfor].sort().join(", ")} deltar men är inte med i deltagarlistan.`);
      }
      if (a.varje_person) for (const q of grupp) {
        let n = 0; deltar.forEach((l, k) => { if (k.startsWith(a.id + "|") && l.includes(q)) n++; });
        if (n !== a.varje_person) brott("AKTIVITET", q, `Deltar ${n} gånger i ${namn}, ska vara ${a.varje_person}.`, false);
      }
    }

    // team (docs/team.md): varje pass hör till ett team som finns, och teamens behov täcks. Lån mellan team är
    // tillåtet; ett team som saknar personal när ett annat har fler än sitt behov samma pass noteras.
    const team = indata.team || [];
    if (team.length) {
      const tids = team.map(t => t.id), namnT = Object.fromEntries(team.map(t => [t.id, t.namn || t.id]));
      const DELT = { morgon: "dag", kvall: "kväll", natt: "natt" };
      const tbehov = (t, wd, del) => {
        let v = 0;
        for (const [k, x] of Object.entries(t.behov || {})) {
          if (k === DAGNAMN[wd]) return Number(x[del] || 0);
          if (k === "alla" || (k === "vardag" && wd < 5) || (k === "helg" && wd >= 5)) v = Number(x[del] || 0);
        }
        return v;
      };
      for (const [pid, rad] of Object.entries(schema)) rad.slice(0, N).forEach((x, d) => {
        if (x && x.team != null && !tids.includes(x.team)) brott("TEAM", pid, `${dagText(d)}: passet hör till teamet ${x.team}, som inte finns.`);
      });
      for (let d = 0; d < N; d++) for (const del of ["morgon", "kvall", "natt"]) {
        const antal = {};
        for (const rad of Object.values(schema)) { const x = rad[d]; if (x && x.dygnsdel === del) antal[x.team] = (antal[x.team] || 0) + 1; }
        const brist = Object.fromEntries(team.map(t => [t.id, tbehov(t, d % 7, del) - (antal[t.id] || 0)]));
        for (const [t, b] of Object.entries(brist)) if (b > 0) {
          const over = Object.entries(brist).filter(([, bu]) => bu < 0).map(([u]) => namnT[u]);
          brott("TEAM", null, `${dagText(d)} ${DELT[del]}: ${namnT[t]} har ${antal[t] || 0} av ${b + (antal[t] || 0)}${over.length ? `, fast ${over.join(", ")} har fler än sitt behov.` : "."}`, false);
        }
      }
    }

    // kompetens (docs/kompetens.md): minst så många med kompetensen i tjänst per dag och dygnsdel. Mjukt: det som
    // fattas är en varning (kompetensvakans), aldrig ett brott.
    const krav = indata.kompetenskrav || [];
    if (krav.length) {
      const knamn = Object.fromEntries((indata.kompetenser || []).map(k => [k.id, k.namn || k.id]));
      const har = Object.fromEntries((indata.personal || []).map(p => [p.id, p.kompetenser || []]));
      const DELK = { morgon: "dag", kvall: "kväll", natt: "natt" };
      const kbehov = (k, wd, del) => {
        let v = 0;
        for (const [nyckel, x] of Object.entries(k.behov || {})) {
          if (nyckel === DAGNAMN[wd]) return Number(x[del] || 0);
          if (nyckel === "alla" || (nyckel === "vardag" && wd < 5) || (nyckel === "helg" && wd >= 5)) v = Number(x[del] || 0);
        }
        return v;
      };
      const tnamn = Object.fromEntries((indata.team || []).map(t => [t.id, t.namn || t.id]));
      for (const k of krav) for (let d = 0; d < N; d++) for (const del of ["morgon", "kvall", "natt"]) {
        const b = kbehov(k, d % 7, del); if (!b) continue;
        let n = 0;  // krav per team (beslut 43): bara pass som arbetas i teamet räknas
        for (const [pid, rad] of Object.entries(schema)) { const x = rad[d]; if (x && x.dygnsdel === del && (har[pid] || []).includes(k.kompetens) && (!k.team || x.team === k.team)) n++; }
        const i = k.team ? ` i ${tnamn[k.team] || k.team}` : "";
        if (n < b) brott("KOMPETENS", null, `${dagText(d)} ${DELK[del]}${i}: ${n} av ${b} med ${knamn[k.kompetens] || k.kompetens} i tjänst.`, false);
      }
    }

    const behov = Array.from({ length: 7 }, () => ({}));
    for (const [k, v] of Object.entries(indata.behov || {})) {
      const idx = k === "vardag" ? [0, 1, 2, 3, 4] : k === "helg" ? [5, 6] : k === "alla" ? [0, 1, 2, 3, 4, 5, 6] : [DAGNAMN.indexOf(k)];
      idx.forEach(i => (behov[i] = v));
    }
    // jämn bemanning (princip, mjuk): över- och underbemanning ska fördelas jämnt mellan dag och kväll
    if (r.jamn_bemanning !== "av") for (let w = 0; w < Math.floor(N / 7); w++) {
      const s = { over: { morgon: 0, kvall: 0 }, under: { morgon: 0, kvall: 0 } };
      for (let d = w * 7; d < w * 7 + 7; d++) for (const del of ["morgon", "kvall"]) {
        const antal = behov[d % 7][del] || 0;
        let n = 0; for (const l of Object.values(alla)) for (const [dd, , , p] of l) if (dd === d && behovsdel(p) === del) n++;
        s.over[del] += Math.max(0, n - antal); s.under[del] += Math.max(0, antal - n);
      }
      for (const [sort, text] of [["over", "över behovet"], ["under", "vakanta"]])
        if (Math.abs(s[sort].morgon - s[sort].kvall) >= 3) brott("JAMN_BEMANNING", null, `Vecka ${w + 1}: ${s[sort].morgon} pass ${text} på dagen men ${s[sort].kvall} på kvällen; fördelningen mellan dag och kväll är ojämn.`, false);
    }
    let vakanser = 0;
    for (let d = 0; d < N; d++) for (const [del, antal] of Object.entries(behov[d % 7])) {
      let n = 0; for (const l of Object.values(alla)) for (const [dd, , , p] of l) if (dd === d && behovsdel(p) === del) n++;
      if (n < antal) { vakanser += antal - n; brott("BEHOV", null, `${dagText(d)}: ${antal - n} vakant ${del === "kvall" ? "kvälls" : del}pass.`, false); }
    }
    // jour (docs/regelverk.md): så många jourer per natt som behovet. Mjukt: det som saknas är en varning.
    if (indata.jour) {
      const jb = [0, 0, 0, 0, 0, 0, 0];
      for (const [k, v] of Object.entries(indata.jour.behov || {})) {
        const idx = k === "vardag" ? [0, 1, 2, 3, 4] : k === "helg" ? [5, 6] : k === "alla" ? [0, 1, 2, 3, 4, 5, 6] : [DAGNAMN.indexOf(k)];
        for (const i of idx) if (i >= 0) jb[i] = Number(v) || 0;
      }
      for (let d = 0; d < N; d++) {
        let n = 0; for (const rad of Object.values(schema)) { const x = rad[d]; if (x && x.jourdel === 1) n++; }
        if (n < jb[d % 7]) brott("BEHOV", null, `${dagText(d)}: ${jb[d % 7] - n} vakant jourpass.`, false);
      }
    }
    // starttider (docs/starttider.md): av dagbehovet ska så många börja vid varje tid. Mjukt: en varning.
    const stL = (((indata.starttider || {}).morgon) || []).map(x => [tid(x.tid), Number(x.antal) || 0]).sort((a, b) => a[0] - b[0]);
    if (stL.length) for (let d = 0; d < N; d++) {
      let kvar = Number(behov[d % 7].morgon || 0);
      for (const [t, antal] of stL) {
        const a = Math.min(antal, kvar); kvar -= a; if (a <= 0) continue;
        let n = 0; for (const rad of Object.values(schema)) { const x = rad[d]; if (x && x.dygnsdel === "morgon" && tid(x.start) === t) n++; }
        if (n < a) brott("STARTTID", null, `${dagText(d)}: ${n} av ${a} dagpass börjar kl ${klocka(t)}.`, false);
      }
    }
    // sluttider för kvällspassen (docs/starttider.md): av kvällsbehovet ska så många sluta vid varje tid. Mjukt.
    const slL = (((indata.starttider || {}).kvall) || []).map(x => [tid(x.tid), Number(x.antal) || 0]).sort((a, b) => a[0] - b[0]);
    if (slL.length) for (let d = 0; d < N; d++) {
      let kvar = Number(behov[d % 7].kvall || 0);
      for (const [t, antal] of slL) {
        const a = Math.min(antal, kvar); kvar -= a; if (a <= 0) continue;
        let n = 0; for (const rad of Object.values(schema)) { const x = rad[d]; if (x && x.dygnsdel === "kvall" && tid(x.slut) % DYGN === t % DYGN) n++; }
        if (n < a) brott("STARTTID", null, `${dagText(d)}: ${n} av ${a} kvällspass slutar kl ${klocka(t)}.`, false);
      }
    }
    // minsta bemanning på golvet under aktiviteter (behov, mjukt)
    for (const a of Object.values(akt)) {
      const minst = a.minst_pa_golvet || 0; if (!minst) continue;
      for (const d of aktivitetsdagar(a, W, indata.start_iso_vecka)) for (let t0 = tid(a.start); t0 < tid(a.slut); t0 += 15) {
        const t = d * DYGN + t0, inne = (s, e) => (s <= t && t < e) || (cyk && s <= t + L && t + L < e) || (cyk && s <= t - L && t - L < e);
        let n = 0; for (const l of Object.values(alla)) for (const [, s, e] of l) if (inne(s, e)) n++;
        for (const [s, e] of borta) if (inne(s, e)) n--;
        if (n < minst) { vakanser += minst - n; brott("BEHOV", null, `${dagText(d)} kl ${klocka(t0)} under ${a.namn || a.id}: ${n} på golvet, minst ${minst}.`, false); }
      }
    }
    return { giltigt: !fel.length, dygnsbryt: klocka(dbDag), veckobryt: r.veckobryt, brott: fel, varningar: varn, vakanser };
  }
  return { kontrollera };
})();

if (typeof module !== "undefined") module.exports = GRANSKNING;
