# CALMEPS

Henter meteorologi fra MET Norways MEPS-modell (2,5 km) og lager inndata til CALMET:
`3D.DAT`, `CLOUD.DAT` og en QA-tidsserie i Excel. Du velger senter i et kart, domenestørrelse og
periode. Programmet laster ned bare det utsnittet som trengs (OPeNDAP fra thredds.met.no).

Programmet finnes ferdig kompilert for Mac (Apple Silicon), Windows (x64 og ARM64) og Linux ARM64
(f.eks. Fedora Asahi Remix på Mac M1/M2).

## Installasjon

Last ned riktig fil under [Releases](../../releases/latest).

| Plattform | Fil | Første oppstart |
|---|---|---|
| Mac (M1 og nyere) | `CALMEPS-macOS-AppleSilicon.zip` | Pakk ut og flytt `CALMEPS.app` til Programmer. Høyreklikk på appen og velg **Åpne** første gang (appen er ikke signert). Alternativt: `xattr -dr com.apple.quarantine /Applications/CALMEPS.app` |
| Windows 10/11 på vanlig PC | `CALMEPS-Windows-x64.zip` | Pakk ut mappen og start `CALMEPS.exe`. Velg **Mer informasjon → Kjør likevel** hvis SmartScreen advarer. `CALMEPS-cli.exe` er samme program for kommandolinjen |
| Windows 11 på ARM (Parallels på Mac, Snapdragon-PC) | `CALMEPS-Windows-ARM64.zip` | Som over. Bruk denne i stedet for x64-versjonen; den kjører uten emulering og er mye raskere |
| Fedora på Mac M1/M2 (Asahi), annen Linux ARM64 | `CALMEPS-Linux-aarch64.tar.gz` | `tar xzf CALMEPS-Linux-aarch64.tar.gz` og start `./CALMEPS/CALMEPS`. Kjør `./CALMEPS/legg-til-i-menyen.sh` én gang for å få CALMEPS med ikon i programmenyen |

Linux-versjonen er bygget på Ubuntu 22.04 ARM64 (glibc 2.35) og virker på nyere distribusjoner.
Byggejobben sjekker at alle biblioteker kan lastes med 16 KB minnesider, som Asahi-kjernen bruker.
Den trenger X11 eller XWayland (standard i Fedora). Hvis vinduet ikke åpnes, installer
`sudo dnf install libxcb libX11 libXft fontconfig`.

## Bruk

1. **Senter:** søk etter adresse eller sted, klikk i kartet, eller skriv inn breddegrad/lengdegrad
   eller UTM-koordinater.
2. **Domene:** velg 10, 15, 40 eller 100 km. Det er siden i et kvadrat rundt senteret (±5, ±7,5,
   ±20 og ±50 km). Det røde kvadratet i kartet er domenet. Det blå viser omtrent hvilket utsnitt av
   MEPS-gitteret som hentes (domenet + 2 celler à 2,5 km på hver side).
3. **Periode:** fra- og til-dato. Hver måned kjøres som en egen prosess, så flere prosesser hjelper
   bare når perioden går over flere måneder.
4. **E-post:** MET Norway krever at nedlastinger kan identifiseres. Adressen sendes som HTTP
   User-Agent, bare til thredds.met.no.
5. **Start historisk uttrekk** henter fra arkivet. **Prognose** henter nyeste varsel.
6. **QA-figur** lager månedsmidler fra QA-filen (krever hele måneder med data).

Perioden kan ikke slutte etter dagens dato: arkivet har ingen data for framtidige dager, og de
ville blitt fylt med kopier av forrige dag. Mangler en dag i arkivet, fylles den med forrige dag,
og det står i loggen.

Stabilitetsklassene (Pasquill-Gifford) i QA-filen bruker solhøyden i QA-punktet. Lav sol gir
svak innstråling, og det regnes som natt når sola er under horisonten.

Valgene huskes til neste gang. **Lag også Lakes CALPUFF View-format** er på som standard: da
legges 3D.DAT-filene fra kjøringen også i Lakes-format i `CALMET_READY_3D_Lakes/` i utmappen.
På kommandolinjen slås dette av med `--ikke-lakes`.

### UTM-sone

Sonen må angis, fordi koordinatene i 3D.DAT og vindretningene skrives i UTM og må stemme med
CALMET-prosjektet. **Automatisk** bruker følgende regel: under 9° Ø → 32,
under 15° Ø → 33, ellers 35. Velg sonen manuelt hvis CALMET-prosjektet bruker en annen.

### Fra CALMET.inp eller CALPUFF.inp

**Hent fra CALMET.inp / CALPUFF.inp** leser gitteret (NX, NY, DGRIDKM, XORIGKM, YORIGKM),
UTM-sonen og perioden. Senteret settes midt i gitteret, og domenet settes til det minste valget
som dekker gitteret. `CLOUD.DAT` lages da også direkte på CALMET-gitteret (MCLOUD=2), og
`ALL_CLOUD.DAT` samler alle månedene. Flytter du senteret etterpå, lages ingen CLOUD.DAT.
Bare UTM-projeksjon (PMAP = UTM) støttes. Tidssonen (ABTZ) leses også, slik at tidene i
CLOUD.DAT blir riktige for CALMET-kjøringen (se under).

### Tid i 3D.DAT og CLOUD.DAT

3D.DAT skrives i UTC, og CALMET regner selv om til lokal standardtid (ABTZ). CLOUD.DAT leses
derimot i lokal standardtid: CALMET leter etter posten som har samme sluttid som tidssteget
(subrutinen RDCLDN i CALMET). Hver post i CLOUD.DAT gjelder derfor timen som slutter ved
MEPS-tidspunktet, regnet om til lokal tid. For norsk normaltid (UTC+0100) er tidene de samme
som i tidligere versjoner.

### Gjenoppta etter brudd

Et uttrekk over ett til tre år tar mange timer. Stopper det (strømbrudd, nettverk, feil hos MET
eller «Avbryt»), start det på nytt med samme senter, domene og mappe:

- Måneder som er ferdige, hoppes over.
- I en måned som ble avbrutt, brukes dagene som allerede er hentet. Bare resten hentes.
- En dag som ikke lar seg hente innen tidsgrensen (standard 30 min), gis opp og fylles med kopi av
  nabodagen (gap-fill), slik at resten av uttrekket går videre. Loggen lister slike dager til slutt.
- Kryss av **Hent gap-fill-dager på nytt** for å prøve dem igjen senere. Bare de dagene hentes, og
  måneden skrives på nytt.

Hurtiglageret ligger i `_calmeps_gjenoppta/` i utmappen. Dager slettes derfra når måneden er
ferdig uten hull. Endres senter, sone, domene eller CALMET-gitteret, starter uttrekket på nytt.
Ta bort avkryssingen for **Gjenoppta** for å hente alt på nytt.

Måneder laget av eldre versjoner (før 2.2) kjennes også igjen: en komplett 3D.DAT hoppes over, og
gap-fill-dagene leses fra månedsloggen.

### Hvis ingen dager blir hentet

CALMEPS henter data med netCDF-biblioteket. Hvis det ikke får kontakt med MET, men vanlig HTTPS
virker, bytter CALMEPS automatisk til pydap (ren Python, samme sertifikater som resten av programmet). Resultatet er byte for byte det samme. Det står i loggen når det skjer.

Trykk **Test forbindelse til MET**. Testen henter samme fil med to metoder (vanlig HTTPS og
OPeNDAP via netCDF-biblioteket) og viser feilmeldingen. Når en dag mangler, står årsaken også i loggen.

## Resultatfiler

| Fil | Innhold |
|---|---|
| `MEPS_<fra>-<til>_<prosjekt>_<nr>_3D.DAT` | CALMET 3D.DAT, én fil per måned |
| `MEPS_..._CLOUD.DAT`, `ALL_CLOUD.DAT` | Gridded skydekke (MCLOUD=2) på CALMET-gitteret. Bare når gitteret er hentet fra CALMET.inp/CALPUFF.inp |
| `QA_Data_<prosjekt>.xlsx` | Timeserie i MEPS-punktet nærmest senteret |
| `CALMET_READY_3D_Lakes/` | Lakes CALPUFF View-format (standard): `MEPS_..._Lakes.DAT` (3D.DAT 2.1 med CRLF), CLOUD.DAT-filene og `<prosjekt>_Samlet_CLOUD.DAT` |
| `MEPS_..._snowmap.npy`, `..._snowmap_grid.npz` | Snødekke per MEPS-celle (brukes av GEO.DAT-generering) |
| `MEPS_..._<nr>.log` | Logg per måned |
| `_calmeps_gjenoppta/` | Status og hurtiglager for gjenopptak (kan slettes når uttrekket er ferdig) |

## Kommandolinje

```
CALMEPS --lat 63.43 --lon 10.39 --domene 15 --fra 2026-11-01 --til 2026-11-30 \
        --epost navn@firma.no --mappe ./MEPS --kjerner 4
CALMEPS --inp CALMET.inp --epost navn@firma.no --mappe ./calmet_input
CALMEPS --inp CALMET.inp --epost navn@firma.no --mappe ./calmet_input --hent-gap   # prøv gap-fill-dagene igjen
CALMEPS --x 569000 --y 7034000 --sone 33 --domene 40 --prognose --epost navn@firma.no --mappe ./prognose
```

På Mac ligger programmet i `CALMEPS.app/Contents/MacOS/CALMEPS`. På Windows brukes `CALMEPS-cli.exe`.

## Kjøre fra kildekoden

```
python -m pip install -r requirements.txt
python -m calmeps            # GUI
python -m calmeps --help     # kommandolinje
```

Python 3.10 eller nyere med Tkinter. Tester: `python -m pytest`.

## Bygging

`.github/workflows/build.yml` bygger med PyInstaller på macOS (arm64), Windows (x64) og
Ubuntu 22.04 ARM64. Windows bygges både for x64 og ARM64. Hvert bygg kjører selvtester (import, PROJ, GUI og OPeNDAP mot thredds.met.no)
og henter én dag fra MEPS-arkivet med det ferdige programmet. Kjør med `publiser` for å lage en release.

## Lisens, data og vilkår

Kildekoden er lisensiert under [MIT-lisensen](LICENSE).


MEPS-data © MET Norway, lisens [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Bakgrunnskart © Kartverket og © OpenStreetMap-bidragsytere. Stedssøk: Kartverket/Geonorge.
