# Architektur

```
app.py (Streamlit)      schwaerzer/cli.py
          \                   /
           schwaerzer/pipeline.py   analyze() → [Kontrolle] → redact() → verify()
             |            |                 |
   documents/*.py    detection/engine.py    report.py
   (lesen, schwärzen,   (Erkennung, Zusammen-  (JSON/HTML ohne Inhalte)
    Strukturprüfung)     führung, Entscheidung)
             |
          ocr.py (Tesseract)
```

## Datenmodell (`models.py`)

- **Segment** – ein zusammenhängender Text mit genauer Herkunft: PDF-Seite + Zeichenrechtecke,
  Word-Absatz (Dokument, Kopf-/Fußzeile, Fußnote, Kommentar, Textfeld, Diagramm …),
  Excel-Blatt + Zelle, Kommentar, Metadatenfeld, OCR-Text eines Bildes.
- **Finding** – eine Fundstelle: Segment, Start/Ende, Kategorie, Konfidenz, Verfahren, Regel,
  Entscheidung (`auto`, `review`, `approved`, `rejected`). `repr()` zeigt nie den Wert.
- **DocumentResult / QCResult** – Ergebnis und Kontrolle.

## 1. Einlesen (`documents/`)

| Format | Umsetzung |
|---|---|
| **DOCX** | Direkt auf OOXML-Ebene (zip + lxml, ohne Entitäten/Netzzugriff). Ein Absatz wird aus allen Text-Runs zusammengesetzt; jede Fundstelle wird auf die beteiligten `w:t`-Knoten und lokalen Offsets zurückgeführt – Namen, die über mehrere Runs (Formatierungswechsel) verteilt sind, werden korrekt geschwärzt. Erfasst: Haupttext, Tabellen, Kopf-/Fußzeilen, Fuß-/Endnoten, Kommentare, Textfelder, Änderungsverfolgung (eingefügt/gelöscht), Feldfunktionen, Hyperlink-Ziele, Alternativtexte, Formularfelder, Dokumentvariablen, Diagramme, SmartArt, Glossar, Metadaten, eingebettete Bilder (OCR). |
| **XLSX** | Ebenfalls OOXML. Zellen (inkl. Shared Strings, Inline-Strings, Zahlen), Formeln, ausgeblendete Blätter/Zeilen/Spalten, Kommentare (klassisch und „threaded“), Kopf-/Fußzeilen, Blattnamen, definierte Namen, Diagramme, Zeichnungen, Pivot-Caches, Tabellen, externe Verknüpfungen, Metadaten, Bilder (OCR). Spaltenüberschriften und linke Nachbarzellen dienen als Beschriftung („Name“, „IBAN“, „Telefon“ …). |
| **PDF** | PyMuPDF: Text mit Zeichenrechtecken je Glyph, Annotationen, Formularfelder, Links, Lesezeichen, Metadaten/XMP, eingebettete Dateien. Seiten ohne Text bzw. mit großen Bildern werden gerastert und per OCR gelesen. |

## 2. Erkennung (`detection/`)

Mehrstufig, jede Stufe liefert Treffer mit Konfidenz und Verfahren:

1. **Strukturierte Muster mit Validierung** (`patterns.py`, `validators.py`): E-Mail (auch „[at]“),
   IBAN (Länge je Land + Modulo 97), BIC, Kreditkarte (Luhn + Kartenmarke), Kontonummer/BLZ mit
   Beschriftung, Telefon (libphonenumber + deutsche Schreibweisen, Ausschluss von Rechnungs-/
   Auftragsnummern), Steuer-ID (ISO 7064), Steuernummer, SV-Nummer (Prüfziffer),
   Personalausweis/Reisepass (ICAO-Prüfziffer), Krankenversichertennummer, Führerschein,
   beschriftete Kunden-/Personal-/Vertragsnummern, Geburtsdatum (nur mit Kontext), Straße +
   Hausnummer, Postfach, PLZ + Ort.
2. **Beschriftungen** (`detect_by_labels`): Tabellenzellen unter „Name“, „Ansprechpartner“,
   „IBAN“ usw. werden als Ganzes erfasst.
3. **Deutsche Namenserkennung** (`names.py`, Lexikon `data/lexicon.py`): Anreden mit Titeln
   („Herrn Prof. Dr. med. …“), Deklination („Herrn Müllers“), Doppelnamen, Adelsprädikate
   („von“, „zu“), Vorname + Nachname, Grußformeln, Unterschriftsblöcke, „Nachname, Vorname“,
   „z. Hd.“, „geb.“. Umlaute und ae/oe/ue/ss-Schreibweisen werden gleich behandelt.
4. **spaCy** (optional) und **Claude** (optional, `ml.py`).
5. **Zusammenführung** (`engine.py`): Überlappende Treffer derselben Kategorie werden vereinigt –
   ein Wert ergibt genau eine Schwärzungsaktion; Bestätigung durch ein zweites Verfahren erhöht die
   Konfidenz. Einmal erkannte Werte werden im ganzen Dokument nachgesucht (inkl. Umlautvarianten
   und Ziffernfolgen ohne Leerzeichen). Allow-Liste und Kategorieauswahl werden angewendet.
6. **Entscheidung**: Konfidenz ≥ `auto` → automatisch; ≥ `minimum` → Kontrolle; sonst verworfen.
   Fundstellen ohne sichere Positionszuordnung werden nie automatisch geschwärzt.

## 3. Schwärzung

- **PDF:** Redaktionsannotation über die Zeichenrechtecke der Fundstelle (je Zeile vereinigt) und
  `apply_redactions` – der Text wird aus dem Inhaltsstrom entfernt, Bildpixel unter dem Balken
  werden überschrieben. Danach: Annotationen/Links mit Fundstellen löschen, Formularwerte schwärzen,
  Lesezeichen/Metadaten bereinigen, XMP und Anhänge entfernen, Datei komplett neu schreiben
  (`garbage=4`, keine inkrementellen Updates, keine Vorversionen).
- **DOCX/XLSX:** Die betroffenen Zeichen werden in den XML-Knoten ersetzt (`████` bzw.
  `[GESCHWÄRZT]`); Formatierung bleibt erhalten. Änderungsverfolgung wird angenommen, Metadaten,
  Autorennamen, Vorschaubild und EXIF-Daten entfernt; Bilder mit OCR-Fundstellen werden an den
  Stellen geschwärzt und neu kodiert. Excel: Blätter mit personenbezogenen Namen werden umbenannt
  (Bezüge werden nachgezogen), betroffene Formeln durch Werte ersetzt, Zahlenzellen in Text
  umgewandelt, `calcChain.xml` entfernt.
- Das Original wird nie verändert; die Ausgabe entsteht im Arbeitsspeicher.

## 4. Qualitätskontrolle (`pipeline.verify`)

1. Die Ausgabedatei wird mit einem **neuen** Leser eingelesen (unabhängig vom Schwärzungsvorgang).
2. Die komplette Erkennung läuft erneut (ohne KI) → **Restfunde**.
3. Alle ursprünglich gefundenen Werte werden im neuen Text und zusätzlich **roh** gesucht: in
   sämtlichen XML-Texten und -Attributen bzw. dekodierten PDF-Inhaltsströmen, auch in kompakter
   Ziffernform → **Restwerte**.
4. Strukturprüfungen je Format (z. B. keine Redaktionsannotationen übrig, keine Metadaten, keine
   Anhänge, nur ein `%%EOF`, keine Löschmarkierungen, Kommentare entfernt wenn gewünscht,
   eingebettete Objekte, Makros, Prüfbarkeit aller Bilder).
5. Statusermittlung:
   - **Unvollständig**, wenn ein Restfund, Restwert, eine fehlgeschlagene Leck-Prüfung oder eine
     nicht angewendete Fundstelle vorliegt;
   - **nicht vollständig überprüfbar**, wenn eine Abdeckungsprüfung fehlschlägt, unsichere Treffer
     offen sind oder Bereiche nicht prüfbar waren;
   - sonst **vollständig geprüft**.

Die Tests enthalten Negativkontrollen: Wird die ungeschwärzte Originaldatei als „Ergebnis“ geprüft,
muss die Kontrolle fehlschlagen.

## Tests

| Datei | Inhalt |
|---|---|
| `tests/test_validators.py` | Prüfziffernverfahren |
| `tests/test_detection.py` | Erkennung, deutsche Namensformen, Falsch-Positive |
| `tests/test_documents.py` | DOCX/XLSX/PDF Ende-zu-Ende inkl. Rohsuche in allen Dateiteilen, Layout-Regressionstest |
| `tests/test_pipeline.py` | Statuslogik, QC-Negativkontrollen, Bericht ohne personenbezogene Daten, Fehlerfälle, KI-Attrappe, CLI |
