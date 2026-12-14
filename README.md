# Schwärzer

Automatische, **irreversible** Schwärzung personenbezogener und vertraulicher Daten in
**PDF-, DOCX- und XLSX-Dateien**, optimiert für deutsche Geschäftsdokumente.

- Erkennt Telefon-/Faxnummern, E-Mail-Adressen, Bankdaten (IBAN, BIC, Konto, Kreditkarte –
  mit Prüfziffernvalidierung), Personennamen, Anreden, Anschriften, Geburtsdaten und
  Identifikationsnummern (Steuer-ID, SV-Nummer, Ausweis, Führerschein, Kunden-/Personalnummern …).
- Entfernt den Text tatsächlich aus der Datei (keine optische Abdeckung): PDF über die
  Redaktionsfunktion von PyMuPDF, Word/Excel direkt im XML – inklusive Kopf-/Fußzeilen, Fußnoten,
  Textfeldern, Kommentaren, Änderungsverfolgung, ausgeblendeten Blättern/Zeilen, Formeln und Metadaten.
- Texterkennung (OCR, Tesseract) für eingescannte Seiten und eingebettete Bilder.
- **Qualitätskontrolle** nach jeder Schwärzung: die Ausgabedatei wird unabhängig neu eingelesen und
  erneut durchsucht. Ergebnis ist einer von vier Status – nie eine ungeprüfte „alles sicher“-Meldung.
- Prüfbericht (JSON/HTML) **ohne** ungeschwärzte personenbezogene Daten.
- Läuft vollständig lokal. Eine KI-Erkennung über die Claude API ist optional und standardmäßig aus.

## Schnellstart

```bash
sudo apt install tesseract-ocr tesseract-ocr-deu      # OCR (optional, aber empfohlen)
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

streamlit run app.py                                   # Oberfläche: http://localhost:8501
# oder Kommandozeile:
python -m schwaerzer eingang/ -o ausgabe/
```

Ausführlich: **[docs/ANLEITUNG.md](docs/ANLEITUNG.md)** (Installation und Bedienung).

## Ergebnisstatus

| Status | Bedeutung |
|---|---|
| **Vollständig geprüft** | Alle Fundstellen geschwärzt, Kontrolle ohne Restfund, alle Bereiche prüfbar. |
| **Geschwärzt, aber nicht vollständig überprüfbar** | Geschwärzt und ohne Restfund, aber es gibt Bereiche, die nicht sicher geprüft werden konnten (z. B. Vektorgrafiken, schlechte OCR-Qualität, eingebettete Objekte) oder offene unsichere Treffer. **Manuelle Sichtprüfung nötig.** |
| **Unvollständig** | Die Kontrolle hat in der Ausgabe noch personenbezogene Daten gefunden. Datei nicht weitergeben. |
| **Fehlgeschlagen** | Datei konnte nicht verarbeitet werden (beschädigt, verschlüsselt, falsches Format). Es wird keine Ausgabe erzeugt. |

Die Kommandozeile gibt den schlechtesten Status als Exit-Code zurück (0/2/3/4, 1 = keine Dateien).

## Dokumentation

- [docs/ANLEITUNG.md](docs/ANLEITUNG.md) – Installation, Oberfläche, Kommandozeile, Konfiguration
- [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md) – Aufbau, Erkennungsstufen, Schwärzung, Qualitätskontrolle
- [docs/DATENSCHUTZ_UND_GRENZEN.md](docs/DATENSCHUTZ_UND_GRENZEN.md) – Datenschutz, KI-Nutzung, **bekannte Grenzen**
- [config.example.json](config.example.json) – Beispielkonfiguration

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Alle Testdaten sind synthetisch (`tests/fixtures.py`). Tests mit OCR werden übersprungen, wenn
Tesseract nicht installiert ist.
