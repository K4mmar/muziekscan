# MuziekScan

Lokale, 100% offline pijplijn en webapp die foto's en PDF's van (enkelvoudige) bladmuziek omzet naar MuseScore (`.mxl` en `.musicxml`).

## Hoe de pijplijn werkt

1. **Invoer (`io_utils.py`)**: Laadt losse foto's (met EXIF-rotatie), meerdere foto's in volgorde, of meerpagina-PDF's (300 DPI).
2. **Beeldvoorbewerking (`preprocess.py`, OpenCV)**:
   - 4-punts paginarand-detectie en perspectiefcorrectie
   - Schaduw- en belichtingsnormalisatie (achtergrond-divisie)
   - Scheefstandcorrectie (deskew via horizontale projectie op notenbalken)
   - Zachte krommingscorrectie (dewarp bij bol staande bladzijden)
   - Adaptieve drempelwaarde en uitsnede boven de eerste notenbalk voor tekst-OCR
3. **Muziekherkenning + Tekst-OCR (`omr/`, `ocr.py`)**:
   - Standaard **homr** (Python-native deep learning, sterk op camerafoto's), met pluggable adapters voor **Audiveris** en **oemer**
   - **RapidOCR** (lokaal via ONNX Runtime) voor titel, componist, partijnaam en tempo-aanduiding
4. **Muziektheoretische nacontrole (`postprocess.py`, `music21`)**:
   - Voegt meerdere pagina's samen tot één doorlopende partij
   - Herkent opmaten (anacrusis)
   - Dwingt de werking van voortekens en hersteltekens binnen elke maat af
   - Controleert per maat of de som van noot- en rustwaarden klopt met de maatsoort
   - Conservatief herstel (kleine missende rust ≤ 0,5 tel aanvullen) + duidelijke rode markering `[CHECK: ...]` in MuseScore voor grotere afwijkingen
   - Exporteert zowel `.mxl` (gecomprimeerde MusicXML) als `.musicxml` + `_rapport.json`

## Mappen (ook remote bereikbaar)

- **`samples/`** — Zet hier je eigen bladmuziekfoto's of PDF's in.
- **`output/`** — Hier komen alle gegenereerde `.mxl`, `.musicxml` en `_rapport.json` bestanden uit.

Via de webapp (tab **Remote Mappen**) of via SFTP/bestandsbeheer kun je direct op afstand bestanden in `samples/` zetten en `.mxl`-bestanden uit `output/` ophalen.

## Gebruik

### 1. Webapp starten (lokaal én remote in je netwerk)
```bash
./run_web.sh
```
Open daarna `http://localhost:8000` (of `http://<ip-van-deze-pc>:8000` vanaf je telefoon, tablet of andere laptop).

### 2. CLI — Eén of meerdere foto's/PDF omzetten
```bash
# Eén foto
.venv/bin/muziekscan convert samples/02_etude_scheef_schaduw.jpg

# Meerdere pagina's samenvoegen tot één MuseScore-bestand
.venv/bin/muziekscan convert pagina1.jpg pagina2.jpg pagina3.jpg --name mijn_stuk
```

### 3. CLI — Benchmark draaien op alle bestanden in `samples/`
```bash
.venv/bin/muziekscan benchmark samples -o output
```

### 4. Tests draaien
```bash
.venv/bin/python -m pytest -v
```
