# CALMEPS

Henter meteorologi fra MET Norways MEPS-modell (2,5 km) og lager inndata til CALMET:
`3D.DAT`, `CLOUD.DAT` og en QA-tidsserie i Excel. Du velger senter i et kart, domenestørrelse og
periode. Programmet laster ned bare det utsnittet som trengs (OPeNDAP fra thredds.met.no).

Programmet finnes ferdig kompilert for Mac (Apple Silicon), Windows og Linux ARM64
(f.eks. Fedora Asahi Remix på Mac M1/M2).

## Installasjon

Last ned riktig fil under [Releases](../../releases/latest).

| Plattform | Fil | Første oppstart |
|---|---|---|
| Mac (M1 og nyere) | `CALMEPS-macOS-AppleSilicon.zip` | Pakk ut og flytt `CALMEPS.app` til Programmer. Høyreklikk på appen og velg **Åpne** første gang (appen er ikke signert). Alternativt: `xattr -dr com.apple.quarantine /Applications/CALMEPS.app` |
| Windows 10/11 | `CALMEPS-Windows-x64.zip` | Pakk ut mappen og start `CALMEPS.exe`. Velg **Mer informasjon → Kjør likevel** hvis SmartScreen advarer. `CALMEPS-cli.exe` er samme program for kommandolinjen |
| Fedora på Mac M1/M2 (Asahi), annen Linux ARM64 | `CALMEPS-Linux-aarch64.tar.gz` | `tar xzf CALMEPS-Linux-aarch64.tar.gz` og start `./CALMEPS/CALMEPS` |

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
4. **E-post:** MET Norway krever at nedlastinger kan identifiseres. Adressen legges i `.dodsrc`
   (HTTP User-Agent) i utmappen og sendes bare til thredds.met.no.
5. **Start historisk uttrekk** henter fra arkivet. **Prognose** henter nyeste varsel.
6. **QA-figur** lager månedsmidler fra QA-filen (krever hele måneder med data).

Valgene huskes til neste gang.

### UTM-sone

Sonen må angis, fordi koordinatene i 3D.DAT og vindretningene skrives i UTM og må stemme med
CALMET-prosjektet. **Automatisk** bruker samme regel som MacPuff View og mCALMET (under 9° Ø → 32,
under 15° Ø → 33, ellers 35). Velg sonen manuelt hvis CALMET-prosjektet bruker en annen.

### Fra et MacPuff View- eller mCALMET-prosjekt

**Hent fra prosjektfil (.mpv)** fyller inn navn, senter, sone, periode og minste domene som dekker
CALMET-domenet. Utmappen settes til `calmet_input` ved siden av prosjektfilen. Da lages også
`CLOUD.DAT` på CALMET-gitteret og `ALL_CLOUD.DAT`, akkurat som i MacPuff View.

## Resultatfiler

| Fil | Innhold |
|---|---|
| `MEPS_<fra>-<til>_<prosjekt>_<nr>_3D.DAT` | CALMET 3D.DAT, én fil per måned |
| `MEPS_..._CLOUD.DAT`, `ALL_CLOUD.DAT` | Gridded skydekke (MCLOUD=2). Bare når en `.mpv` ligger i mappen over |
| `QA_Data_<prosjekt>.xlsx` | Timeserie i MEPS-punktet nærmest senteret |
| `MEPS_..._snowmap.npy`, `..._snowmap_grid.npz` | Snødekke per MEPS-celle (brukes av GEO.DAT-generering) |
| `MEPS_..._<nr>.log` | Logg per måned |

## Kommandolinje

```
CALMEPS --lat 63.43 --lon 10.39 --domene 15 --fra 2026-11-01 --til 2026-11-30 \
        --epost navn@firma.no --mappe ./MEPS --kjerner 4
CALMEPS --mpv Prosjekt.mpv --epost navn@firma.no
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
Ubuntu 22.04 ARM64. Hvert bygg kjører selvtester (import, PROJ, GUI og OPeNDAP mot thredds.met.no)
og henter én dag fra MEPS-arkivet med det ferdige programmet. Kjør med `publiser` for å lage en release.

## Lisens, data og vilkår

Kildekoden er lisensiert under [MIT-lisensen](LICENSE).


MEPS-data © MET Norway, lisens [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Bakgrunnskart © Kartverket og © OpenStreetMap-bidragsytere. Stedssøk: Kartverket/Geonorge.
