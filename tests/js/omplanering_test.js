// Kör lättversionens Smart Repair (light/omplanering.js) på en indatafil från tests/test_smart_repair_light.py.
// Läser {indata, akt, korningar, fran, till, handelser, installningar, profiler, sekunder} och skriver underlag och alternativ som JSON.
"use strict";
global.OB = require("../../schemawebb/statisk/ob.js");
global.GRANSKNING = require("../../light/granskning.js");
const OMPL = require("../../light/omplanering.js");
const d = JSON.parse(require("fs").readFileSync(process.argv[2], "utf-8"));
try {
  const U = OMPL.bygg(d.indata, d.akt, d.korningar, d.fran, d.till, d.handelser || {}, d.installningar || {}, d.godkanda || [], d.historik || []);
  const r = OMPL.optimera(U, d.profiler || ["stabilitet"], d.sekunder || 1);
  const grupper = {};
  for (const [pid, p] of Object.entries(U._los.P)) grupper[pid] = p.grupper.map(([id, sids, mx, regel]) => ({ id, pass: [...sids].sort(), max: mx, regel }));
  process.stdout.write(JSON.stringify({ underlag: OMPL.vy(U), fore: r.fore, alternativ: r.alternativ, grupper,
    dagregler: Object.fromEntries(Object.entries(U._los.P).map(([pid, p]) => [pid, p.dagregler.map(x => x[0])])) }));
} catch (e) {
  process.stdout.write(JSON.stringify({ fel: e.message }));
}
