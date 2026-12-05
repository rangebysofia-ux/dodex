"use strict";
// Smart Repair: matematisk omplanering av ett aktiverat grundschema på riktiga datum (docs/smart-repair.md).
// Gränssnittet registrerar störningar och låsningar och visar motorns förslag. Ingen beräkning sker här:
// förhandsvisningen och alla alternativ kommer från servern (schemamotor/omplanering.py och smart_repair.py).
// Laddas efter sidor.js och före app.js. Använder api, esc, IKON, meddela, st, vy, sokvag, ritaMeny från app.js.
// Delas med lättversionen (light/sida.html), som ger egna api, vy, sokvag och ritaMeny och räknar i webbläsaren
// (light/omplanering.js). SR_MILJO säger vad miljön kan: export till Excel, Holly, revisionslogg, polling.

const SR_DELAR = { morgon: "Dag", kvall: "Kväll", natt: "Natt" };
const SR_ORSAK = { sjuk: "Sjuk", vab: "Vård av barn", semester: "Semester", utbildning: "Utbildning", tjanstledig: "Tjänstledig", annan: "Annan frånvaro" };
const SR_PROFIL = {
  stabilitet: ["Stabilitet", "Så få ändrade pass som möjligt"],
  ekonomi: ["Ekonomi", "Lägsta merkostnad för mertid, övertid och vikarier"],
  kontinuitet: ["Kontinuitet", "Ordinarie personal och kända ansikten"],
  balanserad: ["Balanserad", "Viktad avvägning mellan de tre"],
};
const SR_REGEL = { DYGNSVILA: "Dygnsvila", VECKOVILA: "Veckovila", ARBETSTID: "Arbetstid", OVERLAPP: "Överlapp", FRANVARO: "Frånvaro", BEHORIGHET: "Behörighet", BYTE: "Byte",
  HELG: "Ledig helg (lokal regel)", BLOCK_MAX: "Dagar i följd (lokal regel)", NATT_I_RAD: "Nätter i rad (lokal regel)", KVALL_I_RAD: "Kvällar i rad (lokal regel)", BLOCK_MIN: "Enstaka dag (lokal regel)" };
// webben: servern räknar; lättversionen sätter egna värden innan filen laddas
const SR_MILJO = typeof SR_LATT !== "undefined" ? SR_LATT : { excel: true, holly: true, logg: true, server: true };
const SR_DAG = ["sön", "mån", "tis", "ons", "tor", "fre", "lör"];

let SR = null;

function srNyttLage(eid) {
  const idag = new Date();
  const mandag = new Date(idag.getFullYear(), idag.getMonth(), idag.getDate() + ((8 - idag.getDay()) % 7 || 7));
  const sondag = new Date(mandag.getFullYear(), mandag.getMonth(), mandag.getDate() + 6);
  return {
    eid, fran: srIso(mandag), till: srIso(sondag),
    handelser: { franvaro: [], vakanser: [], behov: [], las: { pass: [], dagar: [], personer: [] } },
    inst: { vikarier: [], max_extra_minuter_vecka: 540, timkostnad_kr: null, max_extra_minuter_ar: 12000, berakningsperiod_manader: 4,
      max_snitt_minuter_vecka: 2880, tillat_enstaka_pass: false, ob: true, lage: "period", saldo_minuter: 660, saldo: {} }, tid: 2, vikter: { andringar: 2, kostnad: 1, kontinuitet: 1 },
    forhand: null, fel: null, omp: null, vald: { profil: "stabilitet" }, visa: "efter", panel: null, historik: [],
  };
}
const srIso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const srDagar = (a, b) => { const ut = []; const d = new Date(a + "T12:00"); const s = new Date(b + "T12:00"); while (d <= s) { ut.push(srIso(d)); d.setDate(d.getDate() + 1); } return ut; };
const srKl = iso => iso.slice(11, 16);
const srKr = n => `${Math.round(n).toLocaleString("sv-SE")} kr`;
const srTim = n => `${String(n ?? 0).replace(".", ",")} h`;
const srHelg = ds => { const w = new Date(ds + "T12:00").getDay(); return w === 0 || w === 6; };

// ---------------------------------------------------------------- data
function srUnderlag() { return SR.omp?.utfall?.underlag || SR.forhand?.underlag || null; }
function srForePlan() { return SR.omp?.utfall?.fore?.plan || SR.forhand?.fore?.plan || {}; }
function srAlternativ() {
  const u = SR.omp?.utfall; if (!u) return null;
  if (SR.vald.punkt != null) return u.avvagning?.punkter?.[SR.vald.punkt] || null;
  return u.alternativ?.[SR.vald.profil] || null;
}
function srPlan() { const a = srAlternativ(); return SR.visa === "efter" && a?.forslag ? a.forslag : srForePlan(); }
function srKropp() {
  const inst = { ...SR.inst, timkostnad_kr: SR.inst.timkostnad_kr || null };
  if (inst.lage !== "period") delete inst.saldo;
  return { fran: SR.fran, till: SR.till, handelser: SR.handelser, tid_per_steg_s: SR.tid, installningar: inst, vikter: SR.vikter };
}
const srPeriod = () => (srUnderlag()?.lage || SR.inst.lage) === "period";
const srAntalHandelser = () => { const h = SR.handelser; return h.franvaro.length + h.vakanser.length + h.behov.length + h.las.pass.length + h.las.dagar.length + h.las.personer.length; };

async function srForhandsvisa() {
  const lage = SR;
  const revision = Symbol();
  lage.forhandsrevision = revision;
  lage.laddar = true;
  try {
    const svar = await api("POST", `enheter/${lage.eid}/smart-repair/forhandsvisa`, srKropp());
    if (lage.forhandsrevision === revision) { lage.forhand = svar; lage.fel = null; }
  } catch (e) {
    if (lage.forhandsrevision === revision) { lage.forhand = null; lage.fel = e.message; }
  } finally {
    if (lage.forhandsrevision === revision) lage.laddar = false;
  }
  return SR === lage && lage.forhandsrevision === revision && st.vy === "smartrepair";

}

// ---------------------------------------------------------------- sidan
async function visaSmartRepair(id, oid) {
  st.vy = "smartrepair";
  const akt = await api("GET", `enheter/${id}/${SR_MILJO.server ? "smart-repair/grundscheman" : "aktiveringar"}`);
  await laddaEnhet(id);
  ritaMeny();
  sokvag([["Enheter", "#/"], [st.enhet.namn, `#/e/${id}/oversikt`], ["Smart Repair"]]);
  if (!SR || SR.eid !== id) SR = srNyttLage(id);
  if (st.indata?.timkostnad_kr && !SR.inst.timkostnad_kr) SR.inst.timkostnad_kr = st.indata.timkostnad_kr;
  SR.aktiveringar = akt;
  if (akt.length) {
    const forsta = akt.map(a => a.fran_datum).sort()[0];
    if (SR.fran < forsta && !oid) { SR.fran = forsta; const s = new Date(forsta + "T12:00"); s.setDate(s.getDate() + 6); SR.till = srIso(s); }
  }
  SR.historik = await api("GET", `enheter/${id}/smart-repair`).catch(() => []);
  if (oid) {
    const omplanering = await api("GET", `smart-repair/${oid}`);
    if (String(omplanering.enhet_id ?? omplanering.enhet) !== String(id)) throw new Error("Omplaneringen tillhör en annan enhet.");
    SR.omp = omplanering;
    SR.forhand = null;
    SR.fel = null;
    SR.vald = { profil: "stabilitet" };
    srValjBasta();
    SR.fran = SR.omp.fran; SR.till = SR.omp.till;
    SR.handelser = JSON.parse(JSON.stringify(SR.omp.handelser));
    SR.inst = { ...SR.inst, ...SR.omp.installningar };
    if (SR.omp.vald) SR.vald = SR.omp.vald.punkt != null ? { punkt: SR.omp.vald.punkt } : { profil: SR.omp.vald.profil };
    if (SR.omp.status === "i kö" || SR.omp.status === "kör") srPolla(oid);
  } else if (akt.length) {
    SR.omp = null;
    if (!await srForhandsvisa()) return;
  }
  srRita();
}

function srPolla(oid) {
  startaPollning(async () => {
    const o = await api("GET", `smart-repair/${oid}`);
    if (st.vy !== "smartrepair" || !SR || SR.omp?.id !== oid) return false;
    SR.omp = o;
    if (o.status === "klar" || o.status === "fel") {
      SR.historik = await api("GET", `enheter/${SR.eid}/smart-repair`).catch(() => SR.historik);
      if (o.status === "klar") { SR.visa = "efter"; srValjBasta(); }
      srRita(); return false;
    }
    const s = $("#sr-steg"); if (s) s.textContent = o.steg || "Optimerar …";
    return true;
  });
}

function srValjBasta() {
  const alt = SR.omp?.utfall?.alternativ || {};
  if (!alt[SR.vald.profil] && SR.vald.punkt == null) SR.vald = { profil: Object.keys(alt)[0] || "stabilitet" };
}

function srRita() {
  const id = SR.eid;
  if (!SR.aktiveringar?.length) {
    vy().innerHTML = `${srRubrik()}<section class="kort"><div class="banner info">${IKON.kalender}<div><strong>Inget aktiverat grundschema</strong>
      Smart Repair planerar om ett godkänt och aktiverat grundschema på riktiga datum. Öppna ett schema och tryck ✓ Godkänn och aktivera.</div></div>
      <p style="margin-top:12px"><a class="knapp" href="#/e/${id}/schema">${IKON.schema} Till schemat</a></p></section>`;
    return;
  }
  const o = SR.omp, rakna = o && (o.status === "i kö" || o.status === "kör");
  let h = srRubrik();
  h += `<section class="kort sr-period"><div class="sr-periodrad">
      <div><label for="sr-fran">Från</label><input type="date" id="sr-fran" value="${SR.fran}" ${o ? "disabled" : ""}></div>
      <div><label for="sr-till">Till</label><input type="date" id="sr-till" value="${SR.till}" ${o ? "disabled" : ""}></div>
      ${srGrundval()}
      <div class="sr-lage" role="group" aria-label="Typ av omplanering">${[["period", "Periodomplanering"], ["akut", "Korttidsfrånvaro"]].map(([v, t]) =>
        `<button class="liten" data-sr="lage" data-v="${v}" aria-pressed="${SR.inst.lage === v}" ${o ? "disabled" : ""}>${t}</button>`).join("")}</div>
      <div class="sr-knappar">${o ? `<button data-sr="ny">${IKON.penna} Ny omplanering</button>` : ""}
        ${!o ? `<button class="guld" data-sr="optimera" ${SR.fel || SR.laddar || !SR.forhand ? "disabled" : ""}>${IKON.spela} Optimera</button>` : ""}</div></div>
      <p class="dampad liten" style="margin:10px 0 0">${SR.inst.lage === "period"
        ? `Periodomplanering: grunden justeras inför perioden utifrån kända händelser som semester och utbildning. Ingen mertid eller övertid – arbetstiden räknas över hela perioden och skillnaden förs över som saldo, högst ±${srTim((SR.inst.saldo_minuter ?? 660) / 60)}. Semester och utbildning räknas som arbetstid med passets tid i grundschemat.`
        : "Korttidsfrånvaro: sjukdom, vård av barn och annat med kort varsel. Extra tid räknas som mertid eller övertid."}</p>
      ${SR.fel ? `<div class="banner dalig" style="margin-top:12px">${IKON.stopp}<div><strong>Kan inte planera om</strong>${esc(SR.fel)}</div></div>` : ""}
      ${o?.status === "fel" ? `<div class="banner dalig" style="margin-top:12px">${IKON.stopp}<div><strong>Beräkningen misslyckades</strong>${esc(o.fel || "")}</div></div>` : ""}
      ${rakna ? `<div class="banner info" style="margin-top:12px"><span class="spinner"></span><div><strong id="sr-steg">${esc(o.steg || "Optimerar …")}</strong>Lösaren prövar alla alternativ med samma hårda regler. Det tar oftast några sekunder.</div></div>` : ""}
    </section>`;
  if (SR.laddar) h += `<p class="dampad" role="status">Uppdaterar schemat …</p>`;
  if (SR.laddar || !srUnderlag()) {
    vy().innerHTML = h + (!SR.laddar && !o && srAntalHandelser() ? srStorningskort() : "") + srHistorik();
    srBind();
    return;
  }
  if (o?.status === "klar") h += srAlternativkort();
  h += `<div class="sr-layout"><div class="sr-huvud">${srSchemakort()}${srKapacitetskort()}</div>
    <aside class="sr-sida">${o ? srBeslutskort() : srStorningskort()}${o?.status === "klar" ? srKonsekvenskort() : srForeKort()}</aside></div>`;
  if (o?.status === "klar") h += srVakanskort() + srAvvagningskort();
  h += srHistorik();
  vy().innerHTML = h;
  srBind();
}

function srRubrik() {
  return `<section class="kort">${SR_MILJO.tillbaka ? SR_MILJO.tillbaka(SR.eid) : ""}<div class="rubrikrad"><div style="display:block"><h1>Smart Repair</h1>
    <p class="dampad" style="margin:6px 0 0">Planera om ett godkänt schema när någon är frånvarande eller behovet ändras. Jämför lösarens förslag innan du godkänner en faktisk planering.</p>
    ${SR_MILJO.not ? `<p class="dampad liten" style="margin:6px 0 0">${SR_MILJO.not}</p>` : ""}</div></div></section>`;
}

function srGrundval() {
  // Vid flera aktiveringar på samma datum gäller den senaste.
  const akt = [...SR.aktiveringar].sort((a, b) => b.fran_datum.localeCompare(a.fran_datum) || Number(b.id) - Number(a.id))
    .filter((a, i, alla) => !i || a.fran_datum !== alla[i - 1].fran_datum);
  const aktuell = akt.find(a => a.fran_datum <= SR.fran);
  const byte = akt.some(a => a.fran_datum > SR.fran && a.fran_datum <= SR.till);
  if (SR.omp) return "";
  return `<div class="sr-grund"><label for="sr-grundschema">Grundschema</label>
    <select id="sr-grundschema">
      <option value="" disabled ${aktuell ? "" : "selected"}>Välj aktiverat schema</option>
      ${akt.map(a => `<option value="${a.fran_datum}" ${a === aktuell ? "selected" : ""}>${esc(a.korning_namn)} · ${a.fran_datum}</option>`).join("")}
    </select>${byte ? '<small class="dampad">Perioden omfattar ett byte av grundschema.</small>' : ""}</div>`;
}

// ---------------------------------------------------------------- schemat
function srSchemakort() {
  const u = srUnderlag(), meta = u.meta, plan = srPlan(), fore = srForePlan(), dagar = srDagar(u.fran, u.till);
  const efter = SR.visa === "efter" && srAlternativ()?.forslag, harAlt = !!srAlternativ()?.forslag;
  const per = {}; // person|datum -> [sid]
  for (const [sid, pid] of Object.entries(plan)) { const m = meta[sid]; if (!pid || !m.i_period) continue; (per[pid + "|" + m.datum] ||= []).push(sid); }
  const borta = {}; // pass som personen hade före men inte efter
  if (efter) for (const [sid, pid] of Object.entries(fore)) { if (pid && plan[sid] !== pid && meta[sid].i_period) (borta[pid + "|" + meta[sid].datum] ||= []).push(sid); }
  const franv = {};
  for (const [sid, m] of Object.entries(meta)) if (m.franvaro && m.grund && m.i_period) (franv[m.grund + "|" + m.datum] ||= []).push(sid);
  const las = SR.handelser.las, lastaPers = new Set(las.personer), lastaDagar = new Set(las.dagar);
  const personer = [...u.personal.map(p => ({ ...p, vik: false })), ...(u.vikarier || []).map(v => ({ id: v.id, grad: null, dygnsdelar: v.dygnsdelar, vik: true }))];
  const kan = !SR.omp;
  const raster = (SR.visa === "efter" && srAlternativ()?.raster) || SR.omp?.utfall?.fore?.raster || SR.forhand?.fore?.raster || {};
  const ext = {};
  for (const [pid, l] of Object.entries(u.externa || {})) for (const x of l) (ext[pid + "|" + x.datum] ||= []).push(x);
  const chip = (sid, extra = "") => {
    const m = meta[sid], andrad = efter && plan[sid] !== fore[sid], r = raster[sid];
    const tips = `${SR_DELAR[m.dygnsdel] || m.dygnsdel} ${srKl(m.start)}–${srKl(m.slut)}${r ? ` · rast ${srKl(r.start)}–${srKl(r.slut)}` : m.rast ? ` · rast ${m.rast} min` : ""}${m.sommartid ? ` · ${m.sommartid > 0 ? "en timme längre" : "en timme kortare"} (sommartid)` : ""}${m.ob_kr ? ` · OB ${srKr(m.ob_kr)}` : ""}${andrad ? ` · före: ${fore[sid] || "vakant"}` : ""}${m.last ? " · låst" : ""}${m.ursprung === "faktisk" ? " · faktisk planering" : ""}`;
    return `<button class="sr-pass ${m.dygnsdel || ""}${andrad ? " andrad" : ""}${m.last ? " last" : ""} ${extra}" data-sr="pass" data-sid="${esc(sid)}" data-tips="${esc(tips)}" aria-label="${esc(tips)}">
      ${m.last ? `<i class="sr-las">${IKON.las}</i>` : ""}<span>${srKl(m.start)}–${srKl(m.slut)}</span>${andrad ? `<em>${fore[sid] ? "från " + esc(fore[sid]) : m.franvaro && m.grund ? "ersätter " + esc(m.grund) : "täcker vakans"}</em>` : ""}</button>`;
  };
  let rader = "";
  for (const p of personer) {
    rader += `<tr${p.vik ? ' class="vik"' : ""}><th scope="row"><button class="sr-person" data-sr="person" data-pid="${esc(p.id)}" ${kan && !p.vik ? "" : "disabled"}>
      <b>${esc(p.id)}</b>${lastaPers.has(p.id) ? `<i class="sr-las">${IKON.las}</i>` : ""}<small>${p.vik ? "vikarie" : `${Math.round((p.grad ?? 1) * 100)} % · ${(p.dygnsdelar || ["morgon", "kvall"]).map(d => SR_DELAR[d]?.[0] || d).join("")}`}</small></button></th>`;
    for (const ds of dagar) {
      const k = p.id + "|" + ds;
      let c = (per[k] || []).sort().map(s => chip(s)).join("");
      for (const x of ext[k] || []) c += `<span class="sr-pass extern" data-tips="${esc(`Pass i annan enhet ${srKl(x.start)}–${srKl(x.slut)}. Räknas i vila och arbetstid, flyttas inte.`)}"><span>${srKl(x.start)}–${srKl(x.slut)}</span><em>annan enhet</em></span>`;
      for (const s of franv[k] || []) if (!(per[k] || []).includes(s)) c += `<button class="sr-pass franvaro" data-sr="pass" data-sid="${esc(s)}" data-tips="${esc(`${SR_ORSAK[meta[s].franvaro] || (meta[s].franvaro === "vakans" ? "Vakant" : "Vakant tjänst")} · ${srKl(meta[s].start)}–${srKl(meta[s].slut)}`)}"><span>${srKl(meta[s].start)}–${srKl(meta[s].slut)}</span><em>${esc(SR_ORSAK[meta[s].franvaro] || "Vakant")}</em></button>`;
      if (efter) for (const s of borta[k] || []) if (!meta[s].franvaro) c += `<span class="sr-pass bort andrad" data-tips="Passet gick till ${esc(plan[s] || "ingen (vakant)")}"><span>${srKl(meta[s].start)}–${srKl(meta[s].slut)}</span><em>→ ${esc(plan[s] || "vakant")}</em></span>`;
      rader += `<td class="${srHelg(ds) ? "helg" : ""}${lastaDagar.has(ds) ? " lastdag" : ""}">${c}</td>`;
    }
    rader += "</tr>";
  }
  // vakanta platser
  rader += `<tr class="vakrad"><th scope="row"><span class="sr-person"><b>Vakant</b><small>obemannat behov</small></span></th>`;
  for (const ds of dagar) {
    const v = Object.keys(meta).filter(s => meta[s].datum === ds && meta[s].i_period && !plan[s] && !meta[s].valfri).sort();
    rader += `<td class="${srHelg(ds) ? "helg" : ""}">${v.map(s => `<button class="sr-pass vakant ${meta[s].dygnsdel}${efter && plan[s] !== fore[s] ? " andrad" : ""}" data-sr="vakant" data-sid="${esc(s)}" data-tips="${esc(`${SR_DELAR[meta[s].dygnsdel]} ${srKl(meta[s].start)}–${srKl(meta[s].slut)} · ${meta[s].ursprung === "behovsokning" ? "ökat behov" : "vakant"}${meta[s].kompetens ? " · kräver " + meta[s].kompetens : ""}`)}"><span>${srKl(meta[s].start)}–${srKl(meta[s].slut)}</span><em>${SR_DELAR[meta[s].dygnsdel]}</em></button>`).join("")}</td>`;
  }
  rader += "</tr>";
  const huvud = dagar.map(ds => { const d = new Date(ds + "T12:00");
    return `<th scope="col" class="${srHelg(ds) ? "helg" : ""}"><button class="sr-dag" data-sr="dag" data-ds="${ds}" ${kan ? "" : "disabled"}>${SR_DAG[d.getDay()]} <b>${d.getDate()}/${d.getMonth() + 1}</b>${lastaDagar.has(ds) ? `<i class="sr-las">${IKON.las}</i>` : ""}</button></th>`; }).join("");
  const vaxel = harAlt ? `<div class="chips" role="group" aria-label="Visa schema"><button class="chip" data-sr="visa" data-v="fore" aria-pressed="${SR.visa === "fore"}">Före</button><button class="chip" data-sr="visa" data-v="efter" aria-pressed="${SR.visa === "efter"}">Efter</button></div>` : "";
  const andradeAntal = efter ? Object.keys(plan).filter(s => meta[s].i_period && plan[s] !== fore[s]).length : 0;
  return `<section class="kort sr-schemakort"><div class="rubrikrad"><div style="display:block"><h2 style="margin:0">${efter ? "Schema efter omplanering" : harAlt ? "Schema före omplanering" : "Schema med störningar"}</h2>
      <p class="dampad liten" style="margin:2px 0 0">${efter ? `${andradeAntal} ändrade pass är markerade med guld. Struket = passet har gått till någon annan.` : kan ? "Tryck på ett pass, en medarbetare eller en dag för att registrera frånvaro, vakanser, behov och låsningar." : "Läget efter registrerade störningar, före omplaneringen."}</p></div>${vaxel}</div>
    <div class="sr-tabell"><table class="sr-schema"><thead><tr><th scope="col" class="sr-horn">Medarbetare</th>${huvud}</tr></thead><tbody>${rader}</tbody></table></div>
    <p class="dampad liten" style="margin:10px 0 0">Vila och arbetstid räknas också med passen veckan före och efter perioden. De passen är låsta.${Object.keys(u.externa || {}).length ? " Grå pass med texten annan enhet är pass i andra enheter (samma anställnings-id); de flyttas inte men räknas i vila och arbetstid." : ""} Rasten för varje pass visas när du håller över passet.</p></section>`;
}

function srKapacitetskort() {
  const a = srAlternativ(), rader = (SR.visa === "efter" && a?.kapacitet) || SR.omp?.utfall?.fore?.kapacitet || SR.forhand?.fore?.kapacitet || [];
  const u = srUnderlag(), dagar = srDagar(u.fran, u.till);
  const per = Object.fromEntries(rader.map(r => [r.datum + "|" + r.dygnsdel, r]));
  const cell = r => { if (!r) return `<td></td>`; const k = r.diff < 0 ? "under" : r.diff > 0 ? "over" : "ok";
    return `<td class="${k}" data-tips="${esc(`${SR_DELAR[r.dygnsdel]} ${r.datum}: behov ${r.behov}${r.behov !== r.ordinarie_behov ? ` (ordinarie ${r.ordinarie_behov})` : ""}, i tjänst ${r.bemannade}`)}">${r.diff > 0 ? "+" + r.diff : r.diff < 0 ? "−" + (-r.diff) : "✓"}<small>${r.bemannade}/${r.behov}</small></td>`; };
  const huvud = dagar.map(ds => { const d = new Date(ds + "T12:00"); return `<th class="${srHelg(ds) ? "helg" : ""}">${SR_DAG[d.getDay()]}<br>${d.getDate()}</th>`; }).join("");
  const sum = (SR.visa === "efter" && a?.konsekvenser?.behov?.kapacitet) || (SR.omp?.utfall?.fore?.konsekvenser || SR.forhand?.fore?.konsekvenser)?.behov?.kapacitet || {};
  const chips = [["dag", "Dag"], ["kvall", "Kväll"], ["natt", "Natt"], ["helg", "Helg"]].map(([k, t]) => { const x = sum[k] || {};
    return `<span class="sr-kap ${x.under ? "under" : x.over ? "over" : "ok"}"><b>${t}</b>${x.under ? `−${x.under} under` : ""}${x.under && x.over ? " · " : ""}${x.over ? `+${x.over} över` : ""}${!x.under && !x.over ? "i balans" : ""}</span>`; }).join("");
  return `<section class="kort"><div class="rubrikrad"><h2 style="margin:0">Kapacitet mot behov</h2><div class="sr-kaprad">${chips}</div></div>
    <div class="sr-tabell"><table class="sr-kapacitet"><thead><tr><th></th>${huvud}</tr></thead><tbody>
    ${["morgon", "kvall", "natt"].map(d => `<tr><th scope="row">${SR_DELAR[d]}</th>${dagar.map(ds => cell(per[ds + "|" + d])).join("")}</tr>`).join("")}</tbody></table></div>
    <p class="dampad liten" style="margin:8px 0 0"><span class="sr-prick under"></span> underkapacitet <span class="sr-prick over"></span> överkapacitet (resurs) <span class="sr-prick ok"></span> i balans. ${SR.visa === "efter" && a ? "Efter omplanering." : "Före omplanering."}</p></section>`;
}

// ---------------------------------------------------------------- störningar
function srStorningskort() {
  const h = SR.handelser, u = srUnderlag(), meta = u?.meta || {};
  const pass = sid => meta[sid] ? `${meta[sid].grund || ""} ${meta[sid].datum.slice(5)} ${srKl(meta[sid].start)}–${srKl(meta[sid].slut)}` : sid;
  const rad = (text, typ, i, ikon = "") => `<li>${ikon}<span>${text}</span><button class="lank" data-sr="bort" data-typ="${typ}" data-i="${i}" aria-label="Ta bort">✕</button></li>`;
  const lista = [
    ...h.franvaro.map((f, i) => rad(f.pass_id ? `<b>${esc(SR_ORSAK[f.orsak] || f.orsak)}</b> ${esc(pass(f.pass_id))}` : `<b>${esc(SR_ORSAK[f.orsak] || f.orsak)}</b> ${esc(f.person)} ${esc(f.fran.slice(5))}${f.till && f.till !== f.fran ? "–" + esc(f.till.slice(5)) : ""}`, "franvaro", i)),
    ...h.vakanser.map((v, i) => rad(v.pass_id ? `<b>Vakant pass</b> ${esc(pass(v.pass_id))}` : `<b>Vakant tjänst</b> ${esc(v.person)} hela perioden`, "vakanser", i)),
    ...h.behov.map((b, i) => rad(`<b>Behov ${b.andring > 0 ? "+" : "−"}${Math.abs(b.andring)}</b> ${SR_DELAR[b.dygnsdel]} ${esc(b.datum.slice(5))}${b.kompetens ? ` · kräver ${esc(b.kompetens)}` : ""}`, "behov", i)),
    ...h.las.pass.map((s, i) => rad(`<b>Låst pass</b> ${esc(pass(s))}`, "las-pass", i, IKON.las)),
    ...h.las.dagar.map((d, i) => rad(`<b>Låst dag</b> ${esc(d)}`, "las-dagar", i, IKON.las)),
    ...h.las.personer.map((p, i) => rad(`<b>Låst medarbetare</b> ${esc(p)}`, "las-personer", i, IKON.las)),
  ];
  const vik = SR.inst.vikarier;
  return `<section class="kort"><h2>Störningar och låsningar</h2>
    ${lista.length ? `<ul class="sr-lista">${lista.join("")}</ul>` : `<p class="dampad liten">Inget registrerat än. Tryck på ett pass, en medarbetare eller en dag i schemat.</p>`}
    <h3>Vikarier att tillgå</h3>
    ${vik.length ? `<ul class="sr-lista">${vik.map((v, i) => `<li><span><b>${esc(v.id)}</b> ${v.dygnsdelar.map(d => SR_DELAR[d]).join(", ")} · högst ${v.max_pass} pass${v.kompetenser?.length ? " · " + esc(v.kompetenser.join(", ")) : ""}</span><button class="lank" data-sr="bort-vik" data-i="${i}" aria-label="Ta bort">✕</button></li>`).join("")}</ul>` : ""}
    <form id="sr-vikform" class="sr-mini"><input id="sr-vikid" placeholder="Id-kod, t.ex. V1" maxlength="20" aria-label="Vikariens id-kod">
      <select id="sr-vikdel" aria-label="Dygnsdelar"><option value="morgon,kvall">Dag och kväll</option><option value="morgon">Dag</option><option value="kvall">Kväll</option><option value="natt">Natt</option><option value="morgon,kvall,natt">Alla</option></select>
      <button type="submit" class="liten">Lägg till</button></form>
    ${srPeriod() ? srSaldokort() : ""}
    <details class="sr-detaljer"><summary>Gränser och beräkning</summary><div class="falt" style="margin-top:10px">
      ${srPeriod() ? `<div><label for="sr-saldoram">Saldo mellan perioder, högst ± (h)</label><input id="sr-saldoram" type="number" min="0" max="40" step="0.5" value="${(SR.inst.saldo_minuter ?? 660) / 60}"></div>`
        : `<div><label for="sr-mertid">Mertid/övertid per vecka, högst (h)</label><input id="sr-mertid" type="number" min="0" max="20" step="0.5" value="${(SR.inst.max_extra_minuter_vecka ?? 540) / 60}"></div>`}
      <div><label for="sr-timkost">Timkostnad (kr)</label><input id="sr-timkost" type="number" min="1" step="1" value="${SR.inst.timkostnad_kr || ""}" placeholder="300 (schablon)"></div>
      <div><label for="sr-tid">Tid per optimeringssteg (s)</label><input id="sr-tid" type="number" min="0.5" max="20" step="0.5" value="${SR.tid}"></div>
      ${srPeriod() ? "" : `<div><label for="sr-ar">Mertid/övertid per kalenderår, högst (h)</label><input id="sr-ar" type="number" min="0" max="500" step="1" value="${(SR.inst.max_extra_minuter_ar ?? 12000) / 60}"></div>`}
      <div><label for="sr-snitt">Genomsnitt per vecka, högst (h)</label><input id="sr-snitt" type="number" min="10" max="48" step="0.5" value="${(SR.inst.max_snitt_minuter_vecka ?? 2880) / 60}"></div>
      <div><label for="sr-berp">Beräkningsperiod (månader)</label><input id="sr-berp" type="number" min="1" max="12" step="1" value="${SR.inst.berakningsperiod_manader ?? 4}"></div></div>
      <p class="dampad liten">${srPeriod() ? "Högst 48 h i genomsnitt per vecka under beräkningsperioden (arbetstidslagen) och högst 48 h en enskild vecka." : "Standard enligt arbetstidslagen: högst 200 h mertid eller övertid per kalenderår och högst 48 h i genomsnitt per vecka under fyra månader. Kollektivavtal kan avvika. Mertid och övertid i tidigare godkända omplaneringar räknas in."}</p>
      <label class="sr-check"><input type="checkbox" id="sr-ob" ${SR.inst.ob !== false ? "checked" : ""}> Räkna OB (AB § 21) i kostnaden</label>
      <label class="sr-check"><input type="checkbox" id="sr-enstaka" ${SR.inst.tillat_enstaka_pass ? "checked" : ""}> Tillåt enstaka extrapass (avvikelse från den lokala regeln om block på minst två dagar)</label>
      <h3>Balanserad profil, vikter</h3><div class="falt">
      ${[["andringar", "Stabilitet"], ["kostnad", "Ekonomi"], ["kontinuitet", "Kontinuitet"]].map(([k, t]) => `<div><label for="sr-v-${k}">${t}: <b id="sr-vv-${k}">${SR.vikter[k]}</b></label><input type="range" id="sr-v-${k}" data-vikt="${k}" min="0" max="5" value="${SR.vikter[k]}"></div>`).join("")}</div></details>
    <p style="margin-top:14px"><button class="guld" data-sr="optimera" style="width:100%" ${SR.fel ? "disabled" : ""}>${IKON.spela} Optimera ${srAntalHandelser() ? `(${srAntalHandelser()} registrerade)` : ""}</button></p></section>`;
}

function srSaldokort() {
  const u = srUnderlag(), sal = u?.saldo; if (!sal) return "";
  const h = m => String(Math.round(m / 6) / 10).replace(".", ",");
  return `<h3>Saldo in i perioden</h3><p class="dampad liten">Förslag från förra godkända periodomplaneringen; ändra per person, till exempel från tidrapporteringen. Timmar, minus = skuld.</p>
    <div class="sr-saldo">${Object.entries(sal).map(([pid, x]) => `<label><span>${esc(pid)}${x.arbetstid_minuter ? ` <small class="dampad">${h(x.arbetstid_minuter)} h sem./utb.</small>` : ""}</span>
      <input type="number" step="0.25" min="-40" max="40" data-saldo="${esc(pid)}" value="${h(x.ingaende).replace(",", ".")}" aria-label="Ingående saldo för ${esc(pid)} i timmar"></label>`).join("")}</div>`;
}

function srSaldoResultat(k) {
  if (!k.saldo) return "";
  const h = m => (m > 0 ? "+" : m < 0 ? "−" : "") + String(Math.abs(Math.round(m / 6) / 10)).replace(".", ",");
  const rader = Object.entries(k.saldo).filter(([, x]) => x.andring || x.ingaende);
  return `<div><h3>Saldo till nästa period</h3>${rader.length ? `<ul>${rader.map(([pid, x]) => `<li><span>${esc(pid)} <small class="dampad">${h(x.ingaende)} ${x.andring >= 0 ? "+" : "−"} ${String(Math.abs(Math.round(x.andring / 6) / 10)).replace(".", ",")}</small></span><b class="${Math.abs(x.utgaende) > 600 ? "minus" : ""}">${h(x.utgaende)} h</b></li>`).join("")}</ul>`
    : `<p class="dampad liten">Alla går jämnt upp: inget saldo förs över.</p>`}</div>`;
}

function srForeKort() {
  const k = (SR.omp?.utfall?.fore || SR.forhand?.fore)?.konsekvenser; if (!k) return "";
  return `<section class="kort"><h2>Läget nu</h2><div class="sr-siffror">
    <div><span>Vakanta pass</span><b class="${k.behov.vakanser ? "minus" : ""}">${k.behov.vakanser}</b></div>
    <div><span>Täckningsgrad</span><b>${String(k.behov.tackningsgrad).replace(".", ",")} %</b></div></div>
    <p class="dampad liten" style="margin-top:8px">Efter registrerade störningar, utan omplanering.</p></section>`;
}

// ---------------------------------------------------------------- resultat
function srAlternativkort() {
  const alt = SR.omp.utfall.alternativ || {}, fore = SR.omp.utfall.fore.konsekvenser;
  const kort = Object.entries(alt).map(([p, r]) => {
    const k = r.konsekvenser, vald = SR.vald.punkt == null && SR.vald.profil === p;
    const ok = r.status === "OPTIMAL" || r.status === "FEASIBLE";
    return `<button class="sr-alt${vald ? " vald" : ""}" data-sr="valj" data-profil="${p}" aria-pressed="${vald}">
      <span class="sr-alt-rubrik"><b>${SR_PROFIL[p][0]}</b>${srBevis(r)}</span><small>${SR_PROFIL[p][1]}</small>
      ${ok && k ? `<span class="sr-alt-siffror"><span><b class="${k.behov.vakanser ? "minus" : "plus"}">${k.behov.vakanser}</b> vakanser</span><span><b>${k.arbetsmiljo.andrade_pass}</b> ändrade pass</span>
        <span><b>${srKr(k.ekonomi.merkostnad_kr)}</b> merkostnad</span><span><b>${String(k.kvalitet.ordinarie_andel).replace(".", ",")} %</b> ordinarie</span></span>`
        : `<span class="dampad liten">${esc(r.orsak || (r.fel || []).join(" ") || "Ingen lösning")}</span>`}</button>`;
  }).join("");
  const p = SR.vald.punkt != null ? SR.omp.utfall.avvagning?.punkter?.[SR.vald.punkt] : null;
  return `<section class="kort"><div class="rubrikrad"><h2 style="margin:0">Alternativ</h2><span class="dampad liten">Före: ${fore.behov.vakanser} vakanta pass. Välj ett alternativ för att se schemat och konsekvenserna.</span></div>
    <div class="sr-altgrid">${kort}</div>
    ${p ? `<div class="banner info" style="margin-top:12px">${IKON.graf}<div><strong>Vald punkt på avvägningskurvan</strong>${p.antal_vakanser} vakanser med ${p.andringar} ändrade pass. ${srBevis(p)}</div></div>` : ""}</section>`;
}

function srBevis(r) {
  if (r.status === "OPTIMAL") return `<span class="niva sr-bevisad" data-tips="Lösaren har bevisat optimalt värde för varje steg i den valda målordningen.">Bevisat optimal</span>`;
  if (r.status === "FEASIBLE") return `<span class="niva sr-genomforbar" data-tips="Lösningen håller alla hårda regler, men tidsgränsen räckte inte för att bevisa att den är bäst.">Genomförbar</span>`;
  return `<span class="niva sr-fel">${esc(r.status || "Ingen lösning")}</span>`;
}

function srKonsekvenskort() {
  const a = srAlternativ(); if (!a?.konsekvenser) return "";
  const k = a.konsekvenser, f = SR.omp.utfall.fore.konsekvenser;
  const rad = (t, v, klass = "") => `<li><span>${t}</span><b class="${klass}">${v}</b></li>`;
  return `<section class="kort"><h2>Konsekvenser</h2><div class="sr-kons">
    <div><h3>Behov</h3><ul>${rad("Vakanta pass", `${f.behov.vakanser} → ${k.behov.vakanser}`, k.behov.vakanser ? "minus" : "plus")}${rad("Täckningsgrad", `${String(k.behov.tackningsgrad).replace(".", ",")} %`)}${rad("Saknad kompetens", k.behov.kompetensbrist, k.behov.kompetensbrist ? "minus" : "")}</ul></div>
    <div><h3>Arbetsmiljö</h3><ul>${rad("Ändrade pass", k.arbetsmiljo.andrade_pass)}${rad("Berörda medarbetare", k.arbetsmiljo.berorda_personer)}${k.saldo ? rad("Största saldo efter perioden", srTim(k.saldo_max_h)) : rad("Med mertid/övertid", k.arbetsmiljo.mertid_personer)}${rad("Kortaste vila, berörda", k.arbetsmiljo.kortaste_vila_h == null ? "–" : srTim(k.arbetsmiljo.kortaste_vila_h))}${rad("Extra helgpass", k.arbetsmiljo.extra_helgpass)}${k.arbetsmiljo.referens_minsta_kvar_h != null ? rad(k.arbetsmiljo.referens_typ === "ar" ? "Minsta kvar av årets mertid/övertid" : "Minsta kvar i beräkningsperioden", srTim(k.arbetsmiljo.referens_minsta_kvar_h), k.arbetsmiljo.referens_minsta_kvar_h < 8 ? "minus" : "") : ""}</ul></div>
    <div><h3>Ekonomi</h3><ul>${rad("Merkostnad", srKr(k.ekonomi.merkostnad_kr))}${k.saldo ? "" : rad("Mertid/övertid", srTim(k.ekonomi.mertid_h))}${rad("Vikarietimmar", srTim(k.ekonomi.vikarie_h))}${k.ekonomi.ob_kr != null ? rad("OB för ändrade pass", srKr(k.ekonomi.ob_kr)) : ""}</ul>
      <p class="dampad liten">Uppskattning${k.ekonomi.ob_kr != null ? " med OB enligt AB § 21" + (k.ekonomi.ob_prognos ? " (delvis prognos, inte avtal)" : "") : " utan OB"}${k.ekonomi.individuell_timkostnad ? ", individuell timkostnad där den finns" : ""}${k.ekonomi.schablon ? `, annars schablon ${k.ekonomi.timkostnad_kr} kr/h` : ""}. Ersätter inte lönesystemet.</p></div>
    <div><h3>Kvalitet</h3><ul>${rad("Pass med ordinarie personal", `${String(k.kvalitet.ordinarie_andel).replace(".", ",")} %`)}${rad("Vikariepass", k.kvalitet.vikariepass)}</ul></div>
    ${srSaldoResultat(k)}</div>
    ${a.regelkontroll?.length ? `<div class="banner dalig" style="margin-top:10px">${IKON.stopp}<div><strong>Regelkontrollen hittade brott</strong>${a.regelkontroll.map(b => esc(b.person + ": " + b.text)).join("<br>")}</div></div>`
      : `<div class="banner ok" style="margin-top:10px">${IKON.ok}<div><strong>Regelkontroll utan brott</strong>Granskad två gånger: inom omplaneringen och av den fristående regelkontrollen (dygnsvila, veckovila, rast och rastens placering).</div></div>`}
    ${srAvvikelser()}</section>`;
}

function srAvvikelser() {
  const u = srUnderlag(); if (!u) return "";
  const l = u.lokala_regler, av = u.avvikelser || [];
  const regler = l ? [l.helg && "lediga helger enligt grundschemat är lediga (varannan helg)", l.fredagskvall && "ingen fredagskväll före ledig helg",
    l.block_max && `högst ${l.block_max} arbetsdagar i följd`, l.natt_max_i_rad && `nattpersonal högst ${l.natt_max_i_rad} nätter i rad`,
    l.kvall_max_i_rad && `högst ${l.kvall_max_i_rad} kvällar i rad`, l.block_min && "inga nya enstaka arbetsdagar"].filter(Boolean) : [];
  return `${regler.length ? `<p class="dampad liten" style="margin-top:10px"><b>Lokala regler som följs (inte avtal):</b> ${regler.join(", ")}.</p>` : ""}
    ${av.map(t => `<div class="banner varn" style="margin-top:8px">${IKON.varning}<div><strong>Avvikelse</strong>${esc(t)}</div></div>`).join("")}`;
}

function srVakanskort() {
  const a = srAlternativ(); if (!a?.forslag) return "";
  const meta = SR.omp.utfall.underlag.meta, vak = (a.vakanser || []).filter(s => meta[s]?.i_period);
  if (!vak.length) return `<section class="kort"><h2>Kvarvarande vakanser</h2><p>Alla pass i behovet är bemannade.</p></section>`;
  const av = SR.omp.utfall.avvagning;
  const bevisad = SR.vald.punkt != null
    ? av?.lagsta_bevisad && av.lagsta_vakanser === a.antal_vakanser
    : (a.steg || []).some(s => s.mal === "vakanser" && s.bevisad);
  const lage = bevisad ? "Lösaren har bevisat att det här är det lägsta antalet vakanser."
    : SR.vald.punkt != null && a.bevisad ? `Lösaren har bevisat det lägsta antalet vakanser vid högst ${a.budget} ändrade pass.`
    : "Lägsta möjliga antal vakanser är ännu obevisat.";
  return `<section class="kort"><h2>Kvarvarande vakanser (${vak.length})</h2>
    <p class="dampad liten">${lage} Öppna ett pass för att se vad som hindrar direkt tillsättning.</p>
    <ul class="sr-vaklista">${vak.sort((x, y) => meta[x].start.localeCompare(meta[y].start)).map(s => { const m = meta[s], hinder = (a.blockerande || {})[s] || [];
      return `<li><details><summary><b>${SR_DELAR[m.dygnsdel]} ${esc(m.datum)} ${srKl(m.start)}–${srKl(m.slut)}</b>${m.kompetens ? ` <span class="niva">kräver ${esc(m.kompetens)}</span>` : ""} <span class="dampad liten">${hinder.length} kandidater prövade</span></summary>
        <ul class="sr-hinder">${hinder.map(x => `<li><b>${esc(x.person)}</b>${x.regler.map(r => `<span class="niva sr-r-${r.kod.toLowerCase()}">${SR_REGEL[r.kod] || r.kod}</span> ${esc(r.text)}`).join(" ")}</li>`).join("") || "<li class='dampad'>Ingen i personalen kan arbeta den här dygnsdelen. Lägg till en vikarie.</li>"}</ul></details></li>`; }).join("")}</ul></section>`;
}

function srAvvagningskort() {
  const av = SR.omp.utfall.avvagning; if (!av?.punkter?.length) return "";
  const P = av.punkter, W = 520, H = 230, m = { v: 46, h: 16, t: 28, b: 38 };
  const maxA = Math.max(...P.map(p => p.andringar), 1), minA = Math.min(...P.map(p => p.andringar)), maxV = Math.max(...P.map(p => p.antal_vakanser), 1);
  const x = a => m.v + (maxA === minA ? 0.5 : (a - minA) / (maxA - minA)) * (W - m.v - m.h), y = v => m.t + (1 - v / maxV) * (H - m.t - m.b);
  const linje = P.map((p, i) => `${i ? "L" : "M"}${x(p.andringar).toFixed(1)},${y(p.antal_vakanser).toFixed(1)}`).join("");
  const prickar = P.map((p, i) => { const vald = SR.vald.punkt === i;
    return `<g class="sr-punkt${vald ? " vald" : ""}" data-sr="punkt" data-i="${i}" tabindex="0" role="button" aria-pressed="${vald}" aria-label="${p.antal_vakanser} vakanser med ${p.andringar} ändringar. ${p.bevisad ? "Bevisat optimal inom budgeten" : "Genomförbar"}">
      <circle cx="${x(p.andringar)}" cy="${y(p.antal_vakanser)}" r="${vald ? 9 : 7}"/><text x="${x(p.andringar)}" y="${y(p.antal_vakanser) - 13}" text-anchor="middle">${p.antal_vakanser}</text></g>`; }).join("");
  return `<section class="kort"><div class="rubrikrad"><h2 style="margin:0">Avvägning: behovstäckning mot förändringar</h2></div>
    <p class="dampad liten">Välj en punkt för att jämföra vakanser och ändrade pass. Ändringar räknas från planeringen före störningarna. ${P.every(p => p.bevisad) ? "Punkterna är bevisat optimala inom sina respektive ändringsbudgetar." : "Genomförbara punkter kan förbättras."}</p>
    <svg class="sr-avvagning" viewBox="0 0 ${W} ${H}" role="group" aria-label="Avvägningskurva">
      <line x1="${m.v}" y1="${H - m.b}" x2="${W - m.h}" y2="${H - m.b}" class="axel"/><line x1="${m.v}" y1="${m.t}" x2="${m.v}" y2="${H - m.b}" class="axel"/>
      <text x="${(W + m.v) / 2}" y="${H - 8}" text-anchor="middle" class="etikett">Ändrade pass (${minA}–${maxA})</text>
      <text x="14" y="${(H - m.b + m.t) / 2}" text-anchor="middle" class="etikett" transform="rotate(-90 14 ${(H - m.b + m.t) / 2})">Vakanser</text>
      <path d="${linje}" class="kurva"/>${prickar}</svg></section>`;
}

function srBeslutskort() {
  const o = SR.omp, a = srAlternativ(), kanGodkanna = st.session?.far_godkanna;
  if (o.status !== "klar") return `<section class="kort"><h2>${esc(o.namn)}</h2><p class="dampad">${o.status === "fel" ? "Beräkningen misslyckades." : "Beräknas …"}</p></section>`;
  const valText = SR.vald.punkt != null ? `punkt ${SR.vald.punkt + 1} på avvägningskurvan` : `profilen ${SR_PROFIL[SR.vald.profil][0].toLowerCase()}`;
  const ok = a && (a.status === "OPTIMAL" || a.status === "FEASIBLE") && !a.regelkontroll?.length;
  const h = o.handelser;
  let beslut = "";
  if (o.beslut === "godkand") {
    const v = o.vald || {};
    beslut = `<div class="banner ok">${IKON.ok}<div><strong>Godkänd som faktisk planering</strong>${v.punkt != null ? `Punkt ${v.punkt + 1}` : SR_PROFIL[v.profil]?.[0]} · ${esc(o.beslutad_av || "")} ${o.beslutad_tid ? datum(o.beslutad_tid) : ""}${o.kommentar ? `<br>”${esc(o.kommentar)}”` : ""}</div></div>`;
  } else if (o.beslut === "forkastad") {
    beslut = `<div class="banner varn">${IKON.varning}<div><strong>Förkastad</strong>${esc(o.beslutad_av || "")}${o.kommentar ? ` · ”${esc(o.kommentar)}”` : ""}</div></div>`;
  } else {
    beslut = `<p class="dampad liten">Valt: <b>${valText}</b>. Grundschemat ändras inte. Ett godkänt förslag sparas som faktisk planering och blir utgångsläge för nästa omplanering.</p>
      <label for="sr-kommentar">Kommentar (valfri)</label><input id="sr-kommentar" maxlength="500" placeholder="T.ex. stämt av med berörda">
      <div class="sr-beslutknappar"><button class="primar" data-sr="godkann" ${ok && kanGodkanna ? "" : "disabled"}>${IKON.ok} Godkänn</button><button data-sr="forkasta">Förkasta</button></div>
      ${!kanGodkanna ? `<p class="dampad liten">Bara en chef kan godkänna här.</p>` : ""}${!ok ? `<p class="dampad liten">Alternativet kan inte godkännas.</p>` : ""}`;
  }
  return `<section class="kort"><h2>${esc(o.namn)}</h2>
    <p class="dampad liten">${h.franvaro.length} frånvaro · ${h.vakanser.length} vakanser · ${h.behov.length} behovsändringar · ${h.las.pass.length + h.las.dagar.length + h.las.personer.length} låsningar · skapad av ${esc(o.skapad_av || "")}</p>
    ${beslut}
    <div class="sr-beslutknappar" style="margin-top:12px">${SR_MILJO.server ? `<a class="knapp" href="api/smart-repair/${o.id}/excel?${SR.vald.punkt != null ? "punkt=" + SR.vald.punkt : "profil=" + SR.vald.profil}" download>${IKON.ladda} Excel</a>` : `<button data-sr="excel">${IKON.ladda} Excel</button>`}
      ${SR_MILJO.holly ? `<button data-sr="holly" data-tips="Strukturerat underlag som assistenten Holly kan förklara. Inga namn, inga ändringar.">Underlag till Holly</button>` : ""}</div></section>`;
}

function srHistorik() {
  const l = SR.historik || []; if (!l.length) return "";
  const beslut = { godkand: "godkänd", forkastad: "förkastad" };
  return `<section class="kort"><div class="rubrikrad"><h2 style="margin:0">Tidigare omplaneringar</h2>${SR_MILJO.logg ? `<button class="liten" data-sr="logg">Revisionslogg</button>` : ""}</div>
    <ul class="sr-historik">${l.slice(0, 12).map(o => `<li><a href="#/e/${SR.eid}/smart-repair/${o.id}">${esc(o.namn)}</a><span class="dampad liten">${esc(o.status)}${o.beslut ? " · " + beslut[o.beslut] : ""} · ${datum(o.skapad)}</span></li>`).join("")}</ul>
    <div id="sr-logg"></div></section>`;
}

// ---------------------------------------------------------------- panel för att registrera
function srPanel(innehall) {
  srStangPanel();
  const el = document.createElement("div");
  el.id = "sr-panel"; el.className = "redpanel"; el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", "Pass och planeringsändringar");
  el.innerHTML = `<div class="rubrikrad" style="margin-bottom:8px">${innehall.rubrik}<button class="liten" data-sr="stang" aria-label="Stäng">✕</button></div>${innehall.html}`;
  document.body.appendChild(el);
  (el.querySelector("select, input, button:not([data-sr=stang])") || el.querySelector("button"))?.focus();
}
function srStangPanel() { document.getElementById("sr-panel")?.remove(); }
const srOrsakVal = (id, utan = []) => `<select id="${id}">${Object.entries(SR_ORSAK).filter(([k]) => !utan.includes(k)).map(([k, t]) => `<option value="${k}"${SR.inst.lage === "period" && k === "semester" ? " selected" : ""}>${t}</option>`).join("")}</select>`;

function srPassPanel(sid) {
  const m = srUnderlag().meta[sid]; if (!m) return;
  const h = SR.handelser, harFranvaro = h.franvaro.some(f => f.pass_id === sid), last = h.las.pass.includes(sid);
  if (m.ursprung !== "grundschema" && m.ursprung !== "faktisk") return;
  srPanel({ rubrik: `<h2 style="margin:0">${esc(m.grund || "")} · ${SR_DELAR[m.dygnsdel] || ""} ${esc(m.datum)} ${srKl(m.start)}–${srKl(m.slut)}</h2>`,
    html: `${m.franvaro ? `<div class="banner varn" style="margin-bottom:10px">${IKON.varning}<div><strong>${esc(SR_ORSAK[m.franvaro] || "Vakant")}</strong>Ta bort händelsen i listan för att ångra.</div></div>` : ""}
      ${m.last && !last ? `<p class="dampad liten">Passet är låst (kontext eller låst dag/medarbetare).</p>` : ""}
      ${!m.franvaro && !m.last ? `<div class="falt"><div><label for="sr-orsak">Orsak</label>${srOrsakVal("sr-orsak")}</div></div>
      <div class="sr-beslutknappar" style="margin-top:10px"><button class="primar" data-sr="franvaro-pass" data-sid="${esc(sid)}">Frånvaro detta pass</button>
        <button data-sr="franvaro-dag" data-sid="${esc(sid)}">Frånvaro hela dagen</button><button data-sr="vakant-pass" data-sid="${esc(sid)}">Gör passet vakant</button></div>` : ""}
      ${!m.franvaro && !harFranvaro && (!m.last || last) ? `<div class="sr-beslutknappar" style="margin-top:10px"><button data-sr="las-pass" data-sid="${esc(sid)}">${IKON[last ? "olast" : "las"]} ${last ? "Lås upp passet" : "Lås passet"}</button></div>` : ""}` });
}

function srPersonPanel(pid) {
  const h = SR.handelser, last = h.las.personer.includes(pid), vakant = h.vakanser.some(v => v.person === pid);
  srPanel({ rubrik: `<h2 style="margin:0">${esc(pid)}</h2>`,
    html: `<h3 style="margin-top:0">Frånvaro under flera dagar</h3><div class="falt">
      <div><label for="sr-pf">Från</label><input type="date" id="sr-pf" value="${SR.fran}" min="${SR.fran}" max="${SR.till}"></div>
      <div><label for="sr-pt">Till</label><input type="date" id="sr-pt" value="${SR.fran}" min="${SR.fran}" max="${SR.till}"></div>
      <div><label for="sr-orsak">Orsak</label>${srOrsakVal("sr-orsak")}</div></div>
      <div class="sr-beslutknappar" style="margin-top:10px"><button class="primar" data-sr="franvaro-person" data-pid="${esc(pid)}">Registrera frånvaro</button></div>
      <h3>Övrigt</h3><div class="sr-beslutknappar"><button data-sr="las-person" data-pid="${esc(pid)}">${IKON[last ? "olast" : "las"]} ${last ? "Lås upp medarbetaren" : "Lås medarbetaren"}</button>
      ${vakant ? "" : `<button data-sr="vakant-tjanst" data-pid="${esc(pid)}">Vakant tjänst hela perioden</button>`}</div>
      <p class="dampad liten" style="margin-top:8px">En låst medarbetare behåller sina pass och får inga nya.</p>` });
}

function srDagPanel(ds) {
  const last = SR.handelser.las.dagar.includes(ds), komp = (st.indata?.kompetenser || []);
  srPanel({ rubrik: `<h2 style="margin:0">${esc(ds)}</h2>`,
    html: `<h3 style="margin-top:0">Ändrat behov</h3><div class="falt">
      <div><label for="sr-bdel">Dygnsdel</label><select id="sr-bdel">${Object.entries(SR_DELAR).map(([k, t]) => `<option value="${k}">${t}</option>`).join("")}</select></div>
      <div><label for="sr-bant">Ändring</label><input id="sr-bant" type="number" min="-10" max="10" value="1"></div>
      ${komp.length ? `<div><label for="sr-bkomp">Kräver kompetens</label><select id="sr-bkomp"><option value="">Ingen</option>${komp.map(k => `<option value="${esc(k.id)}">${esc(k.namn || k.id)}</option>`).join("")}</select></div>` : ""}</div>
      <div class="sr-beslutknappar" style="margin-top:10px"><button class="primar" data-sr="behov" data-ds="${ds}">Lägg till behovsändring</button></div>
      <h3>Låsning</h3><div class="sr-beslutknappar"><button data-sr="las-dag" data-ds="${ds}">${IKON[last ? "olast" : "las"]} ${last ? "Lås upp dagen" : "Lås alla pass denna dag"}</button></div>` });
}

// ---------------------------------------------------------------- händelser
async function srUppdatera() {
  srStangPanel();
  const laddning = srForhandsvisa();
  srRita();
  if (await laddning) srRita();
}
const srVaxla = (lista, v) => { const i = lista.indexOf(v); if (i >= 0) lista.splice(i, 1); else lista.push(v); };

document.addEventListener("click", async e => {
  const el = e.target.closest("[data-sr]");
  if (!el || !SR) return;
  const g = el.dataset.sr, h = SR.handelser;
  try {
    switch (g) {
      case "stang": return srStangPanel();
      case "pass":
        if (!SR.omp) srPassPanel(el.dataset.sid);
        else if (el.dataset.tips) srPanel({ rubrik: "<h2>Passdetaljer</h2>", html: `<p>${esc(el.dataset.tips)}</p>` });
        return;
      case "vakant": return;
      case "person": if (!SR.omp) srPersonPanel(el.dataset.pid); return;
      case "dag": if (!SR.omp) srDagPanel(el.dataset.ds); return;
      case "visa": SR.visa = el.dataset.v; return srRita();
      case "lage": if (SR.omp) return; SR.inst.lage = el.dataset.v; return srUppdatera();
      case "valj": SR.vald = { profil: el.dataset.profil }; SR.visa = "efter"; return srRita();
      case "punkt":
        SR.vald = { punkt: +el.dataset.i }; SR.visa = "efter";
        srRita();
        $(`.sr-punkt[data-i="${SR.vald.punkt}"]`)?.focus();
        return;
      case "franvaro-pass": h.franvaro.push({ pass_id: el.dataset.sid, orsak: $("#sr-orsak").value }); return srUppdatera();
      case "franvaro-dag": { const m = srUnderlag().meta[el.dataset.sid]; h.franvaro.push({ person: m.grund, fran: m.datum, till: m.datum, orsak: $("#sr-orsak").value }); return srUppdatera(); }
      case "franvaro-person": { const f = $("#sr-pf").value, t = $("#sr-pt").value;
        if (!f || !t || t < f) return meddela("Kontrollera datumen.");
        h.franvaro.push({ person: el.dataset.pid, fran: f, till: t, orsak: $("#sr-orsak").value }); return srUppdatera(); }
      case "vakant-pass": h.vakanser.push({ pass_id: el.dataset.sid }); return srUppdatera();
      case "vakant-tjanst": h.vakanser.push({ person: el.dataset.pid }); return srUppdatera();
      case "las-pass": srVaxla(h.las.pass, el.dataset.sid); return srUppdatera();
      case "las-person": srVaxla(h.las.personer, el.dataset.pid); return srUppdatera();
      case "las-dag": srVaxla(h.las.dagar, el.dataset.ds); return srUppdatera();
      case "behov": { const n = parseInt($("#sr-bant").value, 10); if (!n) return meddela("Ange en ändring, till exempel 1 eller −1.");
        const b = { datum: el.dataset.ds, dygnsdel: $("#sr-bdel").value, andring: n }; const k = $("#sr-bkomp")?.value; if (k) b.kompetens = k;
        h.behov.push(b); return srUppdatera(); }
      case "bort": { const t = el.dataset.typ, i = +el.dataset.i;
        if (t.startsWith("las-")) h.las[t.slice(4)].splice(i, 1); else h[t].splice(i, 1); return srUppdatera(); }
      case "bort-vik": SR.inst.vikarier.splice(+el.dataset.i, 1); return srUppdatera();
      case "optimera": {
        el.disabled = true;
        const r = await api("POST", `enheter/${SR.eid}/smart-repair`, srKropp());
        location.hash = `#/e/${SR.eid}/smart-repair/${r.id}`; return;
      }
      case "ny": { const behall = { fran: SR.fran, till: SR.till, inst: SR.inst, vikter: SR.vikter, tid: SR.tid };
        SR = { ...srNyttLage(SR.eid), ...behall }; location.hash = `#/e/${SR.eid}/smart-repair`; return; }
      case "godkann": case "forkasta": {
        const kropp = { beslut: g === "godkann" ? "godkand" : "forkastad", kommentar: $("#sr-kommentar")?.value || null };
        if (g === "godkann") Object.assign(kropp, SR.vald.punkt != null ? { punkt: SR.vald.punkt } : { profil: SR.vald.profil });
        if (g === "godkann" && !confirm("Godkänna förslaget som faktisk planering? Grundschemat ändras inte.")) return;
        SR.omp = await api("POST", `smart-repair/${SR.omp.id}/beslut`, kropp);
        SR.historik = await api("GET", `enheter/${SR.eid}/smart-repair`).catch(() => SR.historik);
        meddela(g === "godkann" ? "Förslaget är godkänt som faktisk planering." : "Förslaget är förkastat."); return srRita();
      }
      case "excel": if (SR_MILJO.excel) await SR_MILJO.excel(SR.omp, SR.vald); return;
      case "holly": {
        const d = await api("GET", `smart-repair/${SR.omp.id}/holly`);
        const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
        const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `holly_omplanering_${SR.omp.id}.json`; a.click();
        meddela("Underlaget för Holly är hämtat. Integrationen är förberedd men inte påslagen."); return;
      }
      case "logg": {
        const l = await api("GET", `enheter/${SR.eid}/revisionslogg`);
        const T = { omplanering_skapad: "Omplanering skapad", omplanering_beraknad: "Beräknad", omplanering_godkand: "Godkänd", omplanering_forkastad: "Förkastad", omplanering_export: "Export" };
        $("#sr-logg").innerHTML = `<h3>Revisionslogg</h3><ul class="sr-historik">${l.map(r => `<li><span><b>${esc(T[r.handelse] || r.handelse)}</b> ${esc(r.objekt || "")}</span><span class="dampad liten">${esc(r.anvandare || "system")} · ${datum(r.tid)}</span></li>`).join("") || "<li class='dampad'>Tomt.</li>"}</ul>`;
        return;
      }
    }
  } catch (err) { if (err.message !== "Logga in först.") { meddela(err.message); el.disabled = false; } }
});

function srBind() {
  const f = $("#sr-fran"), t = $("#sr-till");
  const andraPeriod = async () => {
    if (!f.value || !t.value) return;
    if (t.value < f.value) return meddela("Slutdatum är före startdatum.");
    const meta = srUnderlag()?.meta || {};
    SR.fran = f.value; SR.till = t.value;
    const h = SR.handelser, inne = d => d >= SR.fran && d <= SR.till;
    const passInne = sid => inne(meta[sid]?.datum);
    h.franvaro = h.franvaro.filter(x => x.pass_id ? passInne(x.pass_id) : (inne(x.fran) && inne(x.till)));
    h.vakanser = h.vakanser.filter(x => !x.pass_id || passInne(x.pass_id));
    h.behov = h.behov.filter(x => inne(x.datum));
    h.las.dagar = h.las.dagar.filter(inne);
    h.las.pass = h.las.pass.filter(passInne);
    await srUppdatera();
  };
  if (f) f.onchange = andraPeriod;
  if (t) t.onchange = andraPeriod;
  const grund = $("#sr-grundschema");
  if (grund) grund.onchange = () => {
    if (srAntalHandelser() && !confirm("Byta grundschema och rensa registrerade störningar och låsningar?")) return srRita();
    const sista = new Date(grund.value + "T12:00");
    sista.setDate(sista.getDate() + 6);
    SR.fran = grund.value;
    SR.till = srIso(sista);
    SR.handelser = srNyttLage(SR.eid).handelser;
    return srUppdatera();
  };
  const vf = $("#sr-vikform");
  if (vf) vf.onsubmit = async e => {
    e.preventDefault();
    const idv = $("#sr-vikid").value.trim();
    if (!/^[A-Za-z0-9_-]+$/.test(idv)) return meddela("Ange en id-kod med bokstäver och siffror, inga namn.");
    if (SR.inst.vikarier.some(v => v.id === idv) || srUnderlag()?.personal.some(p => p.id === idv)) return meddela("Id-koden finns redan.");
    SR.inst.vikarier.push({ id: idv, dygnsdelar: $("#sr-vikdel").value.split(","), kompetenser: [], max_pass: 5 });
    await srUppdatera();
  };
  const num = (sel, fn) => { const el = $(sel); if (el) el.onchange = () => { fn(el.value); }; };
  num("#sr-mertid", v => { SR.inst.max_extra_minuter_vecka = Math.max(0, Math.round(parseFloat(String(v).replace(",", ".")) * 60) || 0); srUppdatera(); });
  num("#sr-timkost", v => { SR.inst.timkostnad_kr = parseFloat(v) || null; });
  num("#sr-tid", v => { SR.tid = Math.min(20, Math.max(0.5, parseFloat(v) || 2)); });
  const tim = v => Math.max(0, Math.round(parseFloat(String(v).replace(",", ".")) * 60) || 0);
  num("#sr-ar", v => { SR.inst.max_extra_minuter_ar = Math.min(30000, tim(v)); srUppdatera(); });
  num("#sr-snitt", v => { SR.inst.max_snitt_minuter_vecka = Math.min(2880, Math.max(600, tim(v))); srUppdatera(); });
  num("#sr-berp", v => { SR.inst.berakningsperiod_manader = Math.min(12, Math.max(1, parseInt(v) || 4)); srUppdatera(); });
  const ch = (sel, fn) => { const el = $(sel); if (el) el.onchange = () => fn(el.checked); };
  ch("#sr-ob", v => { SR.inst.ob = v; srUppdatera(); });
  num("#sr-saldoram", v => { SR.inst.saldo_minuter = Math.min(2400, tim(v)); srUppdatera(); });
  document.querySelectorAll("[data-saldo]").forEach(el => { el.onchange = () => {
    const t = parseFloat(String(el.value).replace(",", "."));
    SR.inst.saldo = { ...(SR.inst.saldo || {}), [el.dataset.saldo]: Number.isFinite(t) ? Math.round(t * 60) : 0 }; srUppdatera(); }; });
  ch("#sr-enstaka", v => { SR.inst.tillat_enstaka_pass = v; srUppdatera(); });
  document.querySelectorAll("[data-vikt]").forEach(el => { el.oninput = () => { SR.vikter[el.dataset.vikt] = +el.value; $("#sr-vv-" + el.dataset.vikt).textContent = el.value; }; });
  document.querySelectorAll(".sr-punkt").forEach(el => { el.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); el.dispatchEvent(new MouseEvent("click", { bubbles: true })); } }; });
}
document.addEventListener("keydown", e => { if (e.key === "Escape") srStangPanel(); });
window.addEventListener("hashchange", srStangPanel);
