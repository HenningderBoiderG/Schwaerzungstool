# Installation und Bedienung

## 1. Voraussetzungen

| Komponente | Zweck | Pflicht? |
|---|---|---|
| Python 3.10 oder neuer (getestet mit 3.13) | Programm | ja |
| Tesseract OCR mit deutschem Sprachpaket | Texterkennung in Scans und Bildern | dringend empfohlen |
| Paket `anthropic` + Zugang zur Claude API | zusätzliche KI-Erkennung | nein |
| spaCy + Modell `de_core_news_lg` | zusätzliche Namenserkennung | nein |

**Ohne Tesseract** werden Scans und Bilder nicht gelesen. Die Software meldet solche Bereiche dann
ausdrücklich als „nicht prüfbar“, und die Datei kann höchstens den Status
„Geschwärzt, aber nicht vollständig überprüfbar“ erreichen.

## 2. Installation

### Linux (Debian/Ubuntu)

```bash
sudo apt install python3-venv tesseract-ocr tesseract-ocr-deu
cd schwaerzer
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

### macOS

```bash
brew install tesseract tesseract-lang
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

### Windows

1. Python 3 von python.org installieren („Add to PATH“ anhaken).
2. Tesseract installieren (z. B. Installer von UB Mannheim) und bei der Installation das
   Sprachpaket **German** auswählen. Den Installationsordner (z. B. `C:\Program Files\Tesseract-OCR`)
   zur Umgebungsvariable `PATH` hinzufügen.
3. In der Eingabeaufforderung:
   ```bat
   cd schwaerzer
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

### Optionale Komponenten

```bash
pip install -r requirements-optional.txt        # anthropic + spaCy
python -m spacy download de_core_news_lg         # nur wenn spaCy genutzt werden soll
```

### Installation prüfen

```bash
tesseract --list-langs          # muss "deu" enthalten
pip install -r requirements-dev.txt
python -m pytest                # alle Tests sollten bestehen
```

> **Hinweis zu PyMuPDF:** Die Version ist bewusst auf **1.26.5** festgelegt. Neuere Versionen (2.x)
> verschieben nach dem Schwärzen in PDFs nachfolgenden Text um einige Punkt nach links. Bitte nicht
> eigenmächtig aktualisieren; der Test `test_layout_not_shifted` erkennt diesen Fehler.

## 3. Bedienung über die Oberfläche (Streamlit)

```bash
streamlit run app.py
```

Der Browser öffnet `http://localhost:8501`. Die Oberfläche ist nur lokal erreichbar
(Einstellung in `.streamlit/config.toml`).

### Ablauf

1. **Einstellungen (linke Seitenleiste)**
   - *Schwärzungskategorien:* jede Kategorie einzeln an-/abschaltbar.
   - *Erkennungssicherheit:* ab welcher Konfidenz automatisch geschwärzt wird (Standard 0,80) und
     unter welcher Konfidenz Treffer ignoriert werden (Standard 0,40).
   - *OCR:* automatisch (nur Seiten/Bilder ohne Text), immer oder aus.
   - *Datenschutz & Ausgabe:* Kommentare entfernen, Änderungsverfolgung annehmen, Metadaten
     bereinigen, eingebettete Dateien entfernen, Bilder durch Platzhalter ersetzen, Ersetzungsstil
     (`████` oder `[GESCHWÄRZT]`).
   - *KI-Erkennung:* nur hier einschaltbar; siehe Abschnitt 6.
   - *Eigene Begriffe:* Begriffe, die immer geschwärzt werden, und Begriffe, die nie geschwärzt
     werden (z. B. der eigene Firmenname).
2. **Dateien hochladen** – eine oder mehrere PDF-, DOCX- oder XLSX-Dateien.
3. **„1 · Analysieren“** – die Fundstellen werden ermittelt. Je Datei erscheint ein Bereich mit
   - Kennzahlen (erkannt, automatisch, unsicher),
   - Hinweisen (z. B. nicht prüfbare Bilder, ausgeblendete Zeilen),
   - der **Kontrollansicht**: Tabelle aller Fundstellen mit Kategorie, Fundort (Seite / Absatz /
     Blatt und Zelle), Konfidenz und Kontext-Ausschnitt; der Treffer ist mit 【】 markiert.
     Die Spalte **Schwärzen** kann je Zeile an- oder abgehakt werden. Unsichere Treffer sind
     zunächst offen; „Alle unsicheren schwärzen“ / „Alle unsicheren ablehnen“ entscheidet alle auf
     einmal.
   - einem Formular, um **übersehene Begriffe manuell** hinzuzufügen; alle Vorkommen werden gesucht.
4. **„2 · Schwärzen und prüfen“** – die Dateien werden geschwärzt und anschließend unabhängig
   kontrolliert. Angezeigt werden Status, Kennzahlen, die einzelnen Prüfungen und eine Vorschau.
5. **Herunterladen** – je Datei die geschwärzte Datei und den Prüfbericht (JSON), oder alles als ZIP;
   zusätzlich ein gemeinsamer Prüfbericht als HTML.
6. **„Sitzung leeren“** verwirft alle hochgeladenen Daten und Ergebnisse aus dem Arbeitsspeicher.

Bleiben unsichere Treffer offen, werden sie **nicht** geschwärzt und der Status lautet höchstens
„Geschwärzt, aber nicht vollständig überprüfbar“.

## 4. Bedienung über die Kommandozeile

```bash
python -m schwaerzer EINGABE [EINGABE ...] -o AUSGABEORDNER [Optionen]
# nach "pip install ." auch einfach:  schwaerzer ...
```

Eingaben können Dateien oder Ordner sein (Ordner werden rekursiv durchsucht).

| Option | Bedeutung |
|---|---|
| `-o, --output` | Ausgabeordner (Pflicht). Darf nicht dazu führen, dass ein Original überschrieben wird. |
| `-c, --config` | Konfigurationsdatei (JSON), siehe Abschnitt 5 |
| `--categories phone,email,…` | nur diese Kategorien schwärzen |
| `--auto-threshold 0.85` | Schwelle für automatische Schwärzung |
| `--redact-uncertain` | unsichere Treffer ebenfalls schwärzen (es gibt keine manuelle Kontrolle) |
| `--ocr auto\|always\|off` | OCR-Modus |
| `--llm` | zusätzlich KI-Erkennung über die Claude API |
| `--term "Projekt Falke"` | Begriff immer schwärzen (mehrfach verwendbar) |
| `--allow "Musterfirma GmbH"` | Begriff nie schwärzen (mehrfach verwendbar) |
| `--style block\|label` | `████` oder `[GESCHWÄRZT]` |
| `-v` | ausführlichere Ausgabe (ohne Inhalte) |

Beispiele:

```bash
python -m schwaerzer vertraege/ -o geschwaerzt/
python -m schwaerzer brief.pdf tabelle.xlsx -o out/ --redact-uncertain --style label
python -m schwaerzer akte.docx -o out/ -c config.example.json
```

Ergebnis im Ausgabeordner:
- `<name>_geschwaerzt.<endung>` je Datei. Enthält der Dateiname selbst personenbezogene Daten,
  werden diese durch `XXX` ersetzt (z. B. `Brief_an_XXX_XXX_geschwaerzt.docx`).
- `pruefbericht.json` und `pruefbericht.html` für alle Dateien.

Exit-Code: 0 = alles vollständig geprüft, 2 = mindestens eine Datei nicht vollständig überprüfbar,
3 = mindestens eine unvollständig, 4 = mindestens eine fehlgeschlagen, 1 = keine Dateien gefunden.

Ohne `--redact-uncertain` werden unsichere Treffer in der Kommandozeile **nicht** geschwärzt und
führen zum Status 2. Für die Einzelfallprüfung die Oberfläche verwenden.

## 5. Konfiguration

Alle Einstellungen können in einer JSON-Datei hinterlegt werden (Vorlage: `config.example.json`).
Die Datei wird über `-c` angegeben oder über die Umgebungsvariable `SCHWAERZER_CONFIG`.
Nicht angegebene Werte behalten ihre Voreinstellung.

| Schlüssel | Bedeutung | Standard |
|---|---|---|
| `categories.<kategorie>` | Kategorie an/aus: `phone`, `email`, `bank`, `name`, `salutation`, `address`, `birthdate`, `id_number` | alle an |
| `thresholds.auto` | ab dieser Konfidenz automatisch schwärzen | 0.80 |
| `thresholds.minimum` | darunter wird ein Treffer verworfen | 0.40 |
| `thresholds.very_high` | Grenze „sehr hohe Sicherheit“ (Anzeige/Bericht) | 0.95 |
| `ocr.mode` | `auto`, `always`, `off` | auto |
| `ocr.language`, `ocr.dpi` | Tesseract-Sprachen, Auflösung beim Rastern von PDF-Seiten | deu+eng, 300 |
| `ocr.min_word_confidence` | OCR-Wörter unter dieser Tesseract-Konfidenz werden ignoriert | 30 |
| `llm.enabled` | KI-Erkennung | false |
| `llm.model` | Claude-Modell | claude-opus-5-5 |
| `llm.max_chars_per_request` | maximale Textlänge je KI-Anfrage | 12000 |
| `llm.mask_structured_before_sending` | E-Mail, IBAN, Telefon usw. vor dem Senden durch Platzhalter ersetzen | true |
| `privacy.remove_comments` | Kommentare vollständig entfernen statt nur Fundstellen darin zu schwärzen | false |
| `privacy.accept_tracked_changes` | Änderungsverfolgung annehmen (gelöschter Text wird endgültig entfernt) | true |
| `privacy.scrub_metadata` | Autor, Titel, Firma usw. leeren | true |
| `privacy.remove_embedded_files` | eingebettete Dateien/OLE-Objekte entfernen | true |
| `privacy.replace_embedded_images` | alle Bilder durch Platzhalter ersetzen | false |
| `privacy.replacement_style` | `block` (████) oder `label` ([GESCHWÄRZT]) | block |
| `privacy.salutation_include_greeting` | bei „Sehr geehrter Herr …“ die Grußformel mitschwärzen | true |
| `use_spacy` | spaCy verwenden, falls installiert | true |
| `propagate_known_values` | einmal erkannte Werte (z. B. Nachname) überall im Dokument suchen | true |
| `redact_uncertain` | unsichere Treffer ohne Prüfung schwärzen | false |
| `custom_terms` | immer schwärzen | [] |
| `allow_list` | nie schwärzen | [] |

### Konfidenzstufen

| Konfidenz | Behandlung (Standard) |
|---|---|
| 0,95 – 1,00 | sehr sicher, automatisch geschwärzt (z. B. gültige IBAN, E-Mail, „Herr Dr. Max Mustermann“) |
| 0,80 – 0,94 | sicher, automatisch geschwärzt |
| 0,40 – 0,79 | unsicher → Kontrollansicht, Schwärzung nur nach Freigabe |
| unter 0,40 | verworfen |

## 6. KI-Erkennung (optional)

Die KI ergänzt die lokale Erkennung vor allem bei ungewöhnlichen Namen. Sie ist **standardmäßig
ausgeschaltet** und nur über `llm.enabled`, `--llm` oder die Seitenleiste aktivierbar.

Zugang einrichten (einmalig, auf dem eigenen Rechner):

```bash
ant auth login          # Anmeldung im Browser – oder: export ANTHROPIC_API_KEY=...
```

Dabei gilt:
- Es werden nur Textausschnitte übertragen, keine Dateien. Strukturierte Daten (E-Mail, IBAN,
  Telefon, Kennnummern) werden vorher lokal durch Platzhalter ersetzt.
- Jeder KI-Treffer muss sich wortgenau im Dokument wiederfinden lassen; erfundene Treffer werden verworfen.
- Fällt die KI aus (Netzwerk, Ablehnung, Fehler), läuft die lokale Erkennung weiter; im Bericht
  erscheint ein Hinweis.
- Nur Anthropic (Claude) ist angebunden. Ein OpenAI-Anschluss ist **nicht** umgesetzt.

## 7. Prüfbericht

Der Bericht (JSON und HTML) enthält je Datei: Dateiname (bereinigt), Format, Datum, Status,
Anzahl erkannter und geschwärzter Fundstellen je Kategorie, offene unsichere Fundstellen, nicht
prüfbare Bereiche, Ergebnisse der Qualitätskontrolle und jede Fundstelle mit Kategorie, Fundort,
Konfidenz, Verfahren und Entscheidung – **aber nur mit der Zeichenlänge, nie mit dem Wert**.
