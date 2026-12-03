// Läsande simulering. Oberoende av schemaläggaren och av godkännandeflödet.
const PASSFLYTT = (() => {
  const zon = new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Stockholm",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
  function datum(start, d) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(start)) throw Error("Ange periodens startdatum.");
    const t = Date.parse(start+"T12:00:00Z");
    if (!Number.isFinite(t) || new Date(t).toISOString().slice(0,10)!==start) throw Error("Ogiltigt startdatum.");
    return new Date(t+d*86400000).toISOString().slice(0,10);
  }
  function minut(start,d,k) {
    if(k==="24:00"){d++;k="00:00";}
    if(!/^([01]\d|2[0-3]):[0-5]\d$/.test(k)) throw Error("Klockslag saknas eller är ogiltigt.");
    const dag=datum(start,d), lokalt=dag+" "+k, utc=Date.parse(dag+"T"+k+":00Z");
    // Nutida Stockholm: CET eller CEST. Kräv exakt en lokal träff vid klockomställning.
    const treff=[1,2].map(h=>utc-h*3600000).filter(t=>zon.format(t).replace(",","")===lokalt);
    if(treff.length!==1) throw Error("Klockslaget "+lokalt+" är tvetydigt eller saknas vid tidsomställningen.");
    return treff[0]/60000;
  }
  function intervall(start,d,p) {
    if(p.jour || p.jourdel || p.dygnsdel==="jour") throw Error("Jour kräver separat bedömning.");
    if(p.start===p.slut)throw Error("Passets längd är oklar.");
    return [minut(start,d,p.start),minut(start,d+(p.slut<p.start?1:0),p.slut)];
  }
  function prova(rad,fran,till,start,grans=660) {
    try {
      if(!Number.isInteger(till)||till<0||till>=rad.length||!rad[fran]||fran===till)throw Error("Välj en annan dag inom perioden.");
      if(rad[till])return {status:"stopp",text:"Personen har redan ett pass på måldagen."};
      if(!Number.isFinite(grans))throw Error("Vilogränsen saknas.");
      grans=Math.max(660,grans);
      const p=rad[fran],[s,e]=intervall(start,till,p),[os,oe]=intervall(start,fran,p);
      const sida=(riktning)=>{
        for(let d=till+riktning;d>=0&&d<rad.length;d+=riktning)if(d!==fran&&rad[d]){
          const [a,b]=intervall(start,d,rad[d]);return riktning<0?s-b:a-e;
        }
        return null;
      };
      const fore=sida(-1),efter=sida(1),vilor=[fore,efter];
      return {fore,efter,grans,tidsskillnad:(e-s)-(oe-os),status:vilor.some(v=>v!==null&&v<grans)?"stopp":vilor.includes(null)?"okand":"klar"};
    }catch(err){return {status:"okand",text:err.message};}
  }
  function oppna(res,ind,pid,fran){
    const dialog=document.createElement("dialog"),row=res.schema[pid],p=row[fran];
    dialog.innerHTML='<form method="dialog"><h2>Simulera flytt</h2><p></p><label>Periodstart (måndag) <input type="date" name="start"></label> <label>Flytta till <select name="mal"></select></label><p><output aria-live="polite"></output></p><small>Endast simulering. Kontrollerar mellanrum mellan pass och antal pass per dygnsdel, inte full avtals- eller kompetenskontroll.</small><p><button>Stäng</button></p></form>';
    const f=dialog.querySelector("form"),start=f.elements.start,mal=f.elements.mal,out=f.querySelector("output");
    f.querySelector("p").textContent=pid+" · vecka "+(1+Math.floor(fran/7))+" · "+p.start+"–"+p.slut;
    start.value=ind.startdatum||"";start.readOnly=!!ind.startdatum;
    const bem=GRAF.bemanning(res,ind),k=GRAF.behovsdel(p);
    for(let d=0;d<row.length;d++)if(d!==fran)mal.add(new Option("V"+(1+Math.floor(d/7))+" "+["mån","tis","ons","tor","fre","lör","sön"][d%7]+(row[d]?" (upptaget)":""),String(d)));
    const forslag=row.findIndex((v,i)=>!v&&bem[i].vak[k]>0);if(forslag>=0)mal.value=String(forslag);
    function visa(){
      if(!start.value||new Date(start.value+"T12:00:00Z").getUTCDay()!==1){out.textContent="Kan inte bedömas. Ange den måndag då schemat börjar.";return;}
      const d=Number(mal.value),a=prova(row,fran,d,start.value,ind.regler?.dygnsvila_minuter??660);
      const beskriv=v=>v===null?"kan inte bedömas (angränsande pass saknas)":v<0?"överlapp "+(-v)+" min":Math.floor(v/60)+" h "+v%60+" min"+(v<a.grans?" – saknar "+(a.grans-v)+" min":"");
      const status={stopp:"Flytten stoppas",okand:"Kan inte bedömas",klar:"Mellanpassvilan räcker"};
      const bemtext=i=>bem[i].n[k]+"/"+bem[i].b[k];
      out.textContent=status[a.status]+". "+(a.text||("Före: "+beskriv(a.fore)+". Efter: "+beskriv(a.efter)+". Bemanning/behov "+k+": "+datum(start.value,fran)+" "+bemtext(fran)+" → "+(bem[fran].n[k]-1)+"/"+bem[fran].b[k]+"; "+datum(start.value,d)+" "+bemtext(d)+" → "+(bem[d].n[k]+1)+"/"+bem[d].b[k]+". Ändring av passets faktiska längd: "+a.tidsskillnad+" min."));
    }
    start.oninput=mal.onchange=visa;dialog.onclose=()=>dialog.remove();document.body.append(dialog);visa();dialog.showModal();
  }
  return {prova,oppna};
})();
if(typeof module!=="undefined")module.exports=PASSFLYTT;
