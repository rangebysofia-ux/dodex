"use strict";
// Smart Repair i lättversionen: kopplar det delade gränssnittet schemawebb/statisk/smartrepair.js till
// light/omplanering.js (OMPL), som räknar i webbläsaren. Ger de anrop gränssnittet använder (api, vy, IKON,
// laddaEnhet, startaPollning m.fl.) och sparar omplaneringarna i samma lager som enheterna. Grundschemat
// ändras aldrig: ett godkänt förslag sparas som faktisk planering bredvid det. Bara id-koder, aldrig namn.

const SR_LATT = {
  excel: (o, vald) => srLattExcel(o, vald), holly: false, logg: false, server: false,
  tillbaka: () => `<p style="margin:0 0 8px"><button class="lank" data-g="sr-tillbaka">‹ Enheten</button></p>`,
  not: "Lättversionen räknar i webbläsaren med en heuristisk sökning. Förslagen håller samma hårda regler och granskas fristående, men märks alltid som genomförbara: bara webbtjänstens lösare kan bevisa att ett alternativ är bäst.",
};

const IKON = {
  kalender: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4.5" width="18" height="16" rx="2.5"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4"/></svg>',
  schema: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>',
  graf: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 20h18M6 16v-5M11 16V6M16 16v-8M20 16v-3"/></svg>',
  las: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="10" rx="3"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
  olast: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="10" rx="3"/><path d="M8 11V8a4 4 0 0 1 7.5-2"/></svg>',
  penna: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/></svg>',
  ok: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>',
  varning: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17h0"/></svg>',
  stopp: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5h0"/></svg>',
  ladda: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>',
  spela: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>',
};

const vy = () => $("#sida");
const sokvag = () => {};
const ritaMeny = () => { const f = $("#fot"); if (f) f.hidden = true; };
async function laddaEnhet(id) {
  let e = (st.enheter || []).find(x => x.id === id);
  if (!e) { st.enheter = await lager.enheter(); e = st.enheter.find(x => x.id === id); }
  if (!e) throw new Error("Enheten finns inte.");
  st.enhet = e; st.indata = e.indata;
  st.session = { far_godkanna: true };  // i lättversionen är du ensam användare och godkänner själv
}
function startaPollning(fn) {
  const steg = async () => { let igen = false; try { igen = await fn(); } catch { igen = false; } if (igen) setTimeout(steg, 250); };
  setTimeout(steg, 150);
}

// ---------------------------------------------------------------- lagring av omplaneringar
const SRL = { minne: {} };
async function srlLista(eid) {
  if (lager.db) {
    const s = await medTidsgrans(lager.db.collection(`${lager.bas}/e_${eid}/omplaneringar`).get());
    return s.docs.map(d => ({ id: d.id, ...d.data() }));
  }
  return Object.values(lager.lokal().omplaneringar || {}).filter(o => o.enhet === eid);
}
async function srlSpara(o) {
  SRL.minne[o.id] = o;
  if (lager.db) return lager.db.doc(`${lager.bas}/e_${o.enhet}/omplaneringar/${o.id}`).set(JSON.parse(JSON.stringify(o)));
  const d = lager.lokal(); (d.omplaneringar ||= {})[o.id] = o; lager.lokalSpara(d);
}
async function srlHamta(oid) {
  if (SRL.minne[oid]) return SRL.minne[oid];
  const o = (await srlLista(SR?.eid || st.enhet?.id)).find(x => x.id === oid);
  if (!o) throw new Error("Omplaneringen finns inte.");
  return (SRL.minne[oid] = o);
}

// ---------------------------------------------------------------- underlag
async function srlGrund(eid) {
  const kor = await lager.korningar(eid);
  const akt = kor.filter(k => k.godkand).map(k => ({ id: k.id, korning_id: k.id, fran_datum: k.godkand.fran_datum, korning_namn: k.namn }));
  const korningar = Object.fromEntries(kor.filter(k => k.godkand).map(k => [k.id, { resultat: JSON.parse(k.data).resultat }]));
  return { akt, korningar };
}
const srlPlus = (ds, n) => { const d = new Date(ds + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
async function srlGodkanda(eid, utom = null) {
  return (await srlLista(eid)).filter(o => o.beslut === "godkand" && o.id !== utom && o.utfall).map(o => ({
    id: o.id, handelser: o.handelser, plan: OMPL.valdPlan(o.utfall, o.vald), meta: o.utfall.underlag.meta, vikarier: o.installningar?.vikarier || [],
    horisont: o.utfall.underlag.horisont, lage: o.installningar?.lage || "akut", till: o.till, utfall: o.utfall, vald: o.vald })).filter(g => g.plan);
}
async function srlUnderlag(eid, kropp, utom = null) {
  const e = st.enheter.find(x => x.id === eid) || st.enhet, { akt, korningar } = await srlGrund(eid);
  const alla = await srlGodkanda(eid, utom), k0 = srlPlus(kropp.fran, -21), k1 = srlPlus(kropp.till, 21);
  const godkanda = alla.filter(g => g.horisont[1] > k0 && g.horisont[0] <= k1);
  // periodläget: saldoförslag från den senast godkända periodomplaneringen som slutar före perioden
  let forslag = null;
  if (kropp.installningar?.lage === "period") {
    const forra = alla.filter(g => g.lage === "period" && g.till < kropp.fran).sort((a, b) => a.till.localeCompare(b.till)).pop();
    if (forra) {
      const r = forra.vald?.punkt != null ? forra.utfall.avvagning?.punkter?.[forra.vald.punkt] : forra.utfall.alternativ?.[forra.vald?.profil || "stabilitet"];
      forslag = Object.fromEntries(Object.entries(r?.konsekvenser?.saldo || {}).map(([pid, x]) => [pid, x.utgaende]));
    }
  }
  const U = OMPL.bygg(e.indata, akt, korningar, kropp.fran, kropp.till, kropp.handelser, kropp.installningar, godkanda, alla, forslag);
  return { U, bas: godkanda.map(g => g.id) };
}

// ---------------------------------------------------------------- anropen som smartrepair.js gör mot webbtjänsten
async function api(metod, vag, kropp) {
  let m;
  try {
    if ((m = vag.match(/^enheter\/([^/]+)\/aktiveringar$/))) return (await srlGrund(m[1])).akt;
    if ((m = vag.match(/^enheter\/([^/]+)\/smart-repair\/forhandsvisa$/))) {
      const { U, bas } = await srlUnderlag(m[1], kropp), f = OMPL.fore(U);
      return { underlag: OMPL.vy(U), fore: { plan: f, kapacitet: OMPL.kapacitet(U, f), konsekvenser: OMPL.konsekvenser(U, f, f) }, bas_godkanda: bas };
    }
    if ((m = vag.match(/^enheter\/([^/]+)\/smart-repair$/))) {
      if (metod === "GET") return (await srlLista(m[1])).map(({ utfall, ...o }) => o).sort((a, b) => b.skapad - a.skapad);
      await srlUnderlag(m[1], kropp);  // fel i underlaget visas direkt
      const o = { id: nyttId(), enhet: m[1], namn: `Omplanering ${kropp.fran}–${kropp.till}`, fran: kropp.fran, till: kropp.till,
        handelser: JSON.parse(JSON.stringify(kropp.handelser)), installningar: JSON.parse(JSON.stringify(kropp.installningar)),
        status: "kör", steg: "Bygger underlag", skapad: Date.now(), beslut: null, utfall: null };
      await srlSpara(o);
      setTimeout(() => srlKor(o, kropp), 60);
      return { id: o.id };
    }
    if ((m = vag.match(/^smart-repair\/([^/]+)$/))) return await srlHamta(m[1]);
    if ((m = vag.match(/^smart-repair\/([^/]+)\/beslut$/))) return await srlBeslut(await srlHamta(m[1]), kropp);
  } catch (e) { throw new Error(e.message || String(e)); }
  throw new Error("Finns inte i lättversionen.");
}

async function srlKor(o, kropp) {
  try {
    const { U, bas } = await srlUnderlag(o.enhet, kropp);
    const tid = Math.min(5, Math.max(0.5, Number(kropp.tid_per_steg_s) || 2));
    const utfall = OMPL.optimera(U, [], tid);
    for (const p of ["stabilitet", "ekonomi", "kontinuitet", "balanserad"]) {
      o.steg = `Söker: ${SR_PROFIL[p][0].toLowerCase()}`;
      await new Promise(r => setTimeout(r, 30));
      utfall.alternativ[p] = OMPL.optimera(U, [p], tid, kropp.vikter).alternativ[p];
    }
    utfall.underlag = OMPL.vy(U); utfall.bas_godkanda = bas; utfall.heuristik = true;
    Object.assign(o, { status: "klar", steg: null, utfall });
  } catch (e) { Object.assign(o, { status: "fel", steg: null, fel: e.message || String(e) }); }
  try { await srlSpara(o); } catch (e) { meddela("Kunde inte spara omplaneringen: " + e.message); }
}

async function srlBeslut(o, b) {
  if (o.status !== "klar") throw new Error("Omplaneringen är inte färdigberäknad.");
  if (o.beslut) throw new Error("Det finns redan ett beslut för omplaneringen.");
  let vald = null;
  if (b.beslut === "godkand") {
    vald = { profil: b.profil ?? null, punkt: b.punkt ?? null };
    const r = vald.punkt != null ? o.utfall.avvagning?.punkter?.[vald.punkt] : o.utfall.alternativ?.[vald.profil];
    if (!r) throw new Error("Alternativet finns inte.");
    if (!["OPTIMAL", "FEASIBLE"].includes(r.status) || r.fel?.length || r.regelkontroll?.length) throw new Error("Alternativet bryter mot en hård regel och kan inte godkännas.");
    const h = o.utfall.underlag.horisont, nu = (await srlGodkanda(o.enhet, o.id)).filter(g => g.horisont[1] > srlPlus(o.fran, -21) && g.horisont[0] <= srlPlus(o.till, 21)).map(g => g.id).sort();
    if (h && nu.join() !== [...(o.utfall.bas_godkanda || [])].sort().join()) throw new Error("En annan omplanering har godkänts sedan beräkningen. Gör en ny beräkning.");
  }
  Object.assign(o, { beslut: b.beslut, vald, beslutad_av: "du", beslutad_tid: Date.now(), kommentar: (b.kommentar || "").trim() || null });
  await srlSpara(o);
  return o;
}

// ---------------------------------------------------------------- Excel
async function srLattExcel(o, vald) {
  let dl = null;
  try { dl = window.claude && await window.claude.use("downloads"); } catch { dl = null; }
  if (!dl) { meddela("Nedladdning går inte här."); return; }
  try {
    await laddaXlsx();
    const u = o.utfall, U = u.underlag, r = vald?.punkt != null ? u.avvagning?.punkter?.[vald.punkt] : u.alternativ?.[vald?.profil || "stabilitet"];
    if (!r?.forslag) return meddela("Alternativet finns inte.");
    const k = r.konsekvenser, fore = u.fore.plan, rast = r.raster || {}, wb = XLSX.utils.book_new();
    const tid = m => `${m.start.slice(11, 16)}–${m.slut.slice(11, 16)}`, rt = s => rast[s] ? ` (rast ${rast[s].start.slice(11, 16)}–${rast[s].slut.slice(11, 16)})` : "";
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([
      ["Omplanering", o.namn], ["Period", `${o.fran} – ${o.till}`], ["Alternativ", vald?.punkt != null ? `Punkt ${vald.punkt + 1}` : SR_PROFIL[vald?.profil || "stabilitet"][0]],
      ["Läge", U.lage === "period" ? "Periodomplanering (ingen mertid eller övertid, saldo mellan perioder)" : "Korttidsfrånvaro"],
      ["Status", "Genomförbar (heuristik i lättversionen, inte bevisat optimal)"], ["Beslut", o.beslut === "godkand" ? "Godkänd som faktisk planering" : o.beslut === "forkastad" ? "Förkastad" : "Inget beslut"],
      [], ["Vakanser före", k.behov.vakanser_fore], ["Vakanser efter", k.behov.vakanser], ["Ändrade pass", k.arbetsmiljo.andrade_pass], ["Berörda personer", k.arbetsmiljo.berorda_personer],
      ["Mertid/övertid (h)", k.ekonomi.mertid_h], ["Vikarietimmar", k.ekonomi.vikarie_h], ["OB (kr)", k.ekonomi.ob_kr], ["Merkostnad (kr, uppskattning)", k.ekonomi.merkostnad_kr],
      [], ["OB enligt AB 25 § 21" + (k.ekonomi.ob_prognos ? "; delar räknas med prognos (inte avtal)" : "")],
      ["Lokala regler som följts: varannan helg, ingen fredagskväll före ledig helg, dagar i följd, nätter i rad, inga nya enstaka dagar. De är lokala regler, inte avtal."],
      ...(U.avvikelser || []).map(t => ["Avvikelse", t])]), "Sammanfattning");
    const rader = Object.entries(r.forslag).filter(([s]) => U.meta[s].i_period).sort(([a], [b]) => (U.meta[a].datum + U.meta[a].start).localeCompare(U.meta[b].datum + U.meta[b].start))
      .map(([s, p]) => { const m = U.meta[s]; return [m.datum, DELAR[m.dygnsdel] || m.dygnsdel, tid(m), fore[s] || (m.franvaro ? "frånvaro" : "vakant"), (p || "VAKANT") + (p ? rt(s) : ""), p !== fore[s] ? "ändrad" : ""]; });
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([["Datum", "Dygnsdel", "Tid", "Före", "Efter", ""], ...rader]), "Pass");
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([["Regel", "Person", "Beskrivning"], ...(r.regelkontroll || []).map(b => [b.regel, b.person || "", b.text])]), "Regelkontroll");
    if (k.saldo) XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([["Medarbetare", "Ingående saldo (h)", "Arbetstid i perioden (h)", "Bas (h)", "Ändring (h)", "Utgående saldo (h)", "Semester och utbildning som arbetstid (h)"],
      ...Object.entries(k.saldo).sort().map(([pid, x]) => [pid, x.ingaende / 60, x.arbetat / 60, x.bas / 60, x.andring / 60, x.utgaende / 60, x.semester_utbildning / 60].map((v, i) => i ? Math.round(v * 100) / 100 : v)),
      [], ["Periodomplanering: ingen mertid eller övertid. Skillnaden förs över som saldo till nästa period."]]), "Saldo");
    const data = XLSX.write(wb, { type: "array", bookType: "xlsx" });
    await dl.save({ filename: `${(st.enhet?.namn || "enhet").replace(/[^\wåäöÅÄÖ -]/g, "").trim() || "enhet"} – ${o.namn}.xlsx`, data: new Uint8Array(data) });
  } catch (e) { if (e && e.code === "declined") return; meddela(e?.message || "Nedladdningen misslyckades."); }
}

// ---------------------------------------------------------------- vägval
async function srlVag() {
  const m = location.hash.match(/^#\/e\/([^/]+)\/smart-repair(?:\/([^/]+))?$/);
  if (m) { try { await visaSmartRepair(decodeURIComponent(m[1]), m[2] ? decodeURIComponent(m[2]) : undefined); } catch (e) { meddela(e.message); } return; }
  const e = location.hash.match(/^#\/e\/([^/]+)\//);
  if (e && st.vy === "smartrepair") { const en = (st.enheter || []).find(x => x.id === decodeURIComponent(e[1])); srlRensa(); if (en) oppna(en); else visaLista(); }
}
function srlRensa() { history.replaceState(null, "", location.pathname + location.search); }
window.addEventListener("hashchange", srlVag);
document.addEventListener("click", ev => {
  const el = ev.target.closest("[data-g]"); if (!el) return;
  if (el.dataset.g === "smart-repair") {
    const mal = `#/e/${encodeURIComponent(st.enhet.id)}/smart-repair`;
    if (location.hash === mal) srlVag(); else location.hash = mal;
  } else if (el.dataset.g === "sr-tillbaka") { const e = st.enhet; srlRensa(); st.vy = "enhet"; oppna(e, { installningar: true }); }
  else if (st.vy === "smartrepair" && el.dataset.g === "tillbaka") srlRensa();
});
