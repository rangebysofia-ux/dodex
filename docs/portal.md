# Dodex-portalen (dodex.se)

Portalen samlar Dodex-verktygen på en adress, dodex.se: en startsida med ett kort per verktyg, samma utseende överallt och en gemensam list överst för att byta verktyg. Verktygen ligger kvar i sina egna repon och skrivs inte om.

## Arkitekturen och varför

### Separata repon och en portal, inte ett monorepo

Varje verktyg ligger kvar i sitt eget repo. Portalen har bara en lista över verktygen och hämtar dem därifrån.

- **Inget behöver flyttas eller skrivas om.** Ett verktyg som fungerar i dag fungerar likadant i portalen.
- **Ett trasigt verktyg tar inte ned de andra.** Går ett verktyg inte att hämta visas det som "Inte tillgängligt just nu" och resten publiceras som vanligt.
- **Claude Code arbetar i ett repo i taget.** Små repon är lättare att be om ändringar i och lättare att förstå.
- Ett monorepo, alltså alla verktyg i ett och samma repo, ger en mer samlad kod. Men det kräver att allt flyttas, att historiken slås ihop och att alla verktyg följer samma regler för test och publicering. Det är mer förvaltning än det ger.

Portalen ligger i mappen `portal/` i repot `dodex`, Dodex-varumärkets huvudrepo. Då behövs inget nytt repo, och repot är redan publikt, vilket gör GitHub Pages gratis. Vill du hellre ha portalen i ett eget repo kan mappen `portal/` och filen `.github/workflows/portal.yml` flyttas dit som de är.

### Statisk webbplats, inte en app

Portalen består bara av färdiga HTML-filer, ingen server och ingen databas.

- **Gratis och utan drift.** GitHub Pages lagrar och visar filerna. Inget behöver startas om, uppdateras eller betalas.
- **Säkert.** Det finns ingen inloggning eller databas att angripa.
- **Det passar verktygen.** Dodex Schema light och liknande verktyg körs helt i webbläsaren och sparar sina uppgifter där. Verktyg som behöver en server, till exempel webbtjänsten DODEX Scheduler på Render, länkas i stället (typ `lank`, se nedan).

### Tekniken

| Del | Val | Varför |
|---|---|---|
| Sidorna | Vanlig HTML och CSS | Samma sätt som resten av Dodex. Inget byggsteg att lära sig. |
| Verktygslistan | `portal/verktyg.json` | Det enda du normalt ändrar. Ett verktyg = ett stycke text. |
| Bygget | `portal/bygg.py`, bara Pythons standardbibliotek | Inga beroenden som behöver uppdateras. |
| Publicering | GitHub Actions och GitHub Pages | Sker automatiskt när något ändras på `main`, och varje natt. |
| Domän | dodex.se via GitHub Pages | Gratis HTTPS-certifikat som förnyas automatiskt. |

## Hur ett verktyg hämtas in utan att skrivas om

Bygget (`portal/bygg.py`) gör så här för varje verktyg i `verktyg.json`:

1. **Hämtar verktyget orört** från dess repo och lägger det under `dodex.se/<id>/`.
2. **Lägger en ram runt det**, sidan `dodex.se/<id>/`: Dodex-listen överst (logga, verktygets namn, *Byt verktyg* och *Helskärm*) och verktyget självt under, i en inbäddad ruta (iframe). Verktyget ändras inte och vet inte att det ligger i en ram.
3. **Gör ett kort på startsidan** med namn, kort beskrivning och kategori.

Det finns tre typer av verktyg:

| Typ | När | Vad som hämtas |
|---|---|---|
| `fil` | Verktyget är en enda HTML-fil, som `light/schema-light.html` | Filen `fil` i `repo` på grenen `gren` |
| `mapp` | Verktyget är en liten webbplats med flera filer | Mappen `mapp` i `repo`; startsidan är `start` (standard `index.html`) |
| `lank` | Verktyget körs på en server (Render, Streamlit …) | Inget. Kortet länkar till `adress` i en ny flik. |

Verktyg i det här repot kopieras direkt. Verktyg i andra repon laddas ned från GitHub. Ligger ett verktyg i ett **privat** repo behöver portalen en nyckel, se *Privata repon* nedan.

Exemplet i den här första versionen är **Dodex Schema light**. Nattschema, Beordringskompassen och Bemanningsflöde finns med som platshållare med status `kommer` tills deras repon, filer och adresser är ifyllda.

### Lägga till ett verktyg

Öppna `portal/verktyg.json` och lägg till ett stycke i listan `verktyg`, till exempel:

```json
{
  "id": "nattschema",
  "namn": "Nattschema",
  "kort": "Rullande nattscheman med flera förslag att jämföra.",
  "kategori": "Schema",
  "status": "klar",
  "typ": "fil",
  "repo": "rangebysofia-ux/nattschema",
  "gren": "main",
  "fil": "index.html"
}
```

- `id` blir adressen (`dodex.se/nattschema/`). Bara små bokstäver a–z, siffror och bindestreck.
- `status`: `klar`, `beta` (visas med etiketten Beta) eller `kommer` (visas men går inte att öppna).
- `kategori` grupperar korten på startsidan i den ordning kategorierna först förekommer.

Det enklaste är att be Claude Code: *"Lägg till verktyget X från repot Y i Dodex-portalen."*

### Om ett verktyg inte fungerar i ramen

De flesta verktyg som körs i webbläsaren fungerar i ramen utan ändringar. Undantag:

- **Verktyg som länkar med `/` i början** (till exempel `/bilder/logga.png`) letar på fel ställe när de ligger under `dodex.se/<id>/`. Lösning: relativa länkar i verktyget (`bilder/logga.png`), en liten ändring.
- **Verktyg på en server som förbjuder inbäddning** visas inte i ramen. Använd typ `lank`.
- Uppgifter som ett verktyg sparar i webbläsaren (localStorage) gäller per adress. Uppgifter som har sparats i verktyget på en annan adress, till exempel raw.githack.com, syns inte på dodex.se. Spara enheten som fil och öppna den på nya adressen (se `docs/enhetsfil.md`).

## Publicera på dodex.se, steg för steg

Gör steg 1–3 en gång. Sedan publiceras portalen av sig själv.

### 1. Slå ihop ändringen med `main`

Portalen publiceras bara från grenen `main`. När du har provat och säger *publicera* slår Claude Code ihop ändringen med `main` (eller så godkänner du en pull request på GitHub).

### 2. Slå på GitHub Pages

1. Gå till repot `rangebysofia-ux/dodex` på github.com → **Settings** → **Pages**.
2. Under **Build and deployment** → **Source**: välj **GitHub Actions**.
3. Gå till fliken **Actions** → **Portal – dodex.se** → **Run workflow**. Vänta tills båda stegen är gröna (någon minut).
4. Tillbaka under **Settings** → **Pages**: skriv `dodex.se` under **Custom domain** och tryck **Save**.

### 3. Peka domänen dodex.se till GitHub

Logga in hos företaget där du köpte dodex.se (till exempel Loopia, One.com eller Binero) och öppna DNS-inställningarna för domänen. Ta bort eventuella gamla A-poster för `@` och lägg till:

| Typ | Namn (värd) | Värde |
|---|---|---|
| A | @ | 185.199.108.153 |
| A | @ | 185.199.109.153 |
| A | @ | 185.199.110.153 |
| A | @ | 185.199.111.153 |
| AAAA | @ | 2606:50c0:8000::153 |
| AAAA | @ | 2606:50c0:8001::153 |
| AAAA | @ | 2606:50c0:8002::153 |
| AAAA | @ | 2606:50c0:8003::153 |
| CNAME | www | rangebysofia-ux.github.io |

Kontrollera adresserna mot GitHubs egen sida *Managing a custom domain for your GitHub Pages site* innan du sparar, eftersom GitHub kan ändra dem.

Det tar från några minuter upp till ett dygn innan ändringen syns. Under **Settings** → **Pages** står det *DNS check successful* när det fungerar.

### 4. Slå på HTTPS

När DNS-kontrollen är klar: kryssa i **Enforce HTTPS** under **Settings** → **Pages**. Certifikatet kan ta upp till en timme att utfärda första gången.

### 5. Skydda domänen (rekommenderas)

Verifiera dodex.se för ditt GitHub-konto, så att ingen annan kan använda domänen för sina sidor: klicka på din profilbild → **Settings** → **Pages** → **Add a domain**, och lägg in TXT-posten som GitHub visar hos domänleverantören.

### Efter det

- Ändringar i `portal/` eller i `light/schema-light.html` på `main` publiceras automatiskt inom några minuter.
- Varje natt hämtas verktygen i andra repon på nytt, så nya versioner av dem kommer med utan att du gör något. Vill du publicera direkt: **Actions** → **Portal – dodex.se** → **Run workflow**.
- Om ett verktyg inte gick att hämta visas en gul varning i körningen under **Actions**, och verktyget visas som "Inte tillgängligt just nu".

### Privata repon

GitHub låter portalen hämta från publika repon utan vidare. För ett privat repo:

1. github.com → din profilbild → **Settings** → **Developer settings** → **Fine-grained tokens** → **Generate new token**. Välj bara de repon portalen ska läsa, och behörigheten **Contents: Read-only**.
2. I repot `dodex`: **Settings** → **Secrets and variables** → **Actions** → **New repository secret**. Namn: `PORTAL_TOKEN`, värde: nyckeln från steg 1.

Tänk på att ett verktyg som publiceras på dodex.se blir synligt för alla, även om dess repo är privat.

## Prova på egen dator

```bash
python portal/bygg.py
python -m http.server -d _site 8080
```

Öppna sedan http://localhost:8080. Mappen `_site` sparas inte i git.
