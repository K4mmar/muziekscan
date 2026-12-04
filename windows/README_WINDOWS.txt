MuziekScan — Zelfstandige Windows Desktop App
=============================================

Optie 1: Direct starten (snelst, 1 klik)
----------------------------------------
1. Pak deze map uit op je Windows-pc (bijv. in Documenten\MuziekScan).
2. Dubbelklik op:  Start_MuziekScan.bat
   - De eerste keer installeert het script automatisch Python 3.12, alle bibliotheken
     en de lokale OMR-modellen (duurt ~1-2 minuten, daarna 100% offline bruikbaar).
   - Elke volgende keer opent het native MuziekScan-venster binnen ~2 seconden.
3. Je bladmuziek en MuseScore-uitvoer (.mxl) staan in de mappen `samples\` en `output\`.

Optioneel voor extra nauwkeurigheid (Dual-Engine Consensus):
- Installeer Audiveris voor Windows (https://github.com/Audiveris/audiveris/releases).
  MuziekScan herkent Audiveris in `C:\Program Files\Audiveris` automatisch!

Optie 2: Zelf een losse MuziekScan.exe bouwen
---------------------------------------------
Open PowerShell in deze map en draai:
  powershell -ExecutionPolicy Bypass -File .\windows\build_exe.ps1

Daarna vind je de zelfstandige app inclusief icoon in:
  dist\MuziekScan\MuziekScan.exe
