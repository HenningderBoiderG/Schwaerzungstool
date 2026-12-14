# Datenschutz und bekannte Grenzen

## Datenschutz

| Vorgabe | Umsetzung |
|---|---|
| Keine dauerhafte Speicherung der Originale | Oberfläche und Pipeline arbeiten im Arbeitsspeicher. Hochgeladene Dateien werden nicht auf die Festplatte geschrieben; „Sitzung leeren“ verwirft alles. Streamlit speichert Uploads selbst nur im Speicher der Sitzung. |
| Temporäre Dateien löschen | Das Programm legt selbst keine temporären Dateien an. **Ausnahme:** `pytesseract` übergibt Bilder über eine temporäre Datei im System-Temp-Ordner an Tesseract und löscht sie nach jedem Aufruf wieder. Wer das ausschließen muss, setzt OCR auf `off` (nicht lesbare Bereiche werden dann als „nicht prüfbar“ gemeldet). |
| Keine personenbezogenen Daten in Logs | Log-Meldungen enthalten nur Zähler, Kategorien und Fehlertypen. Bei unerwarteten Fehlern werden Ausnahmetyp und Code-Stellen protokolliert, nie die Fehlermeldung (sie könnte Dokumentinhalt enthalten). `Finding.__repr__` maskiert Werte. |
| Prüfbericht ohne Klartext | Der Bericht enthält Fundort, Kategorie, Konfidenz und **Zeichenlänge**, nie den Wert. Personenbezogene Daten im Dateinamen werden durch `XXX` ersetzt. Ein Test sucht alle synthetischen Werte in JSON- und HTML-Bericht. |
| Keine Weitergabe ohne Konfiguration | Ohne `llm.enabled` findet keinerlei Netzwerkverbindung statt. Die Oberfläche bindet nur an `localhost`, Nutzungsstatistik von Streamlit ist abgeschaltet. |
| KI nur wenn aktiviert, nur nötige Ausschnitte | Es wird nur Text übertragen, in Ausschnitten von höchstens `max_chars_per_request` Zeichen. Strukturierte Daten werden vorher lokal maskiert. Wird kein Text gefunden, wird nichts gesendet. |
| Lokal ohne KI möglich | Ja – alle Kernfunktionen inklusive OCR laufen lokal. |
| Originale nie verändern | Originale werden nur gelesen. Die Kommandozeile bricht ab, wenn eine Ausgabe ein Original überschreiben würde. |

**Hinweis zur KI:** Ist die Claude-Erkennung eingeschaltet, verlassen Textausschnitte (mit den
übrigen Namen und Klartext) den Rechner und werden an Anthropic übertragen. Das ist nur zulässig,
wenn dafür eine Rechtsgrundlage bzw. ein Auftragsverarbeitungsvertrag besteht. Die Funktion ist
deshalb standardmäßig aus und wird in der Oberfläche mit einem Warnhinweis angezeigt.

## Bekannte Grenzen

Diese Punkte sind nicht oder nur teilweise umgesetzt. Wo möglich, werden betroffene Bereiche im
Ergebnis als „nicht prüfbar“ gemeldet, damit keine falsche Sicherheit entsteht.

### Erkennung
- **Keine Erkennung ist vollständig.** Namen ohne Anrede, ohne Kontext und außerhalb des Lexikons
  (z. B. seltene ausländische Namen in Fließtext) können übersehen werden. Abhilfe: Kontrollansicht,
  manuelle Begriffe, optional spaCy oder KI.
- Mehrdeutige Wörter („Herr Bauer“ wird erkannt, das Wort „Bauer“ allein nicht sicher) landen
  als unsichere Treffer in der Kontrolle.
- **Firmenadressen** und geschäftliche Kontaktdaten (Zentrale, Info-Adresse) werden ebenfalls
  geschwärzt; die Software unterscheidet nicht zwischen privat und geschäftlich. Ausnahmen über die
  Allow-Liste.
- Geburtsdaten werden nur mit Kontext („geb.“, „Geburtsdatum“) erkannt, nicht jedes Datum.
- Nur Claude ist als KI angebunden; ein OpenAI-Anschluss ist **nicht umgesetzt**.
- Die KI-Anbindung ist nur mit einer Attrappe getestet; es gab keine Live-Tests gegen die Claude API.

### OCR / Bilder
- Handschrift, sehr schlechte Scans, starke Schräglage oder Text in Grafiken werden von Tesseract
  oft nicht gelesen. Bei schlechter OCR-Qualität wird der Bereich als „nicht vollständig prüfbar“
  gemeldet.
- Vektorgrafiken in Word/Excel (EMF/WMF/SVG) werden nicht gelesen, sondern gemeldet.
- **PDF:** Seiten mit echter Textebene werden nur zusätzlich per OCR gelesen, wenn Bilder mehr als
  3 % der Seite einnehmen. Kleine Bilder (z. B. eine eingescannte Unterschrift oder ein Stempel)
  auf einer Textseite werden **nicht** geprüft und nicht gemeldet. Text, der als Vektorpfade
  gezeichnet ist (in Kurven umgewandelte Schrift), wird auf Seiten mit Textebene ebenfalls nicht
  erkannt. Bei solchen Dokumenten OCR auf `always` stellen.
- Die OCR-Schwärzung eines Bildes überschreibt die Pixel der Wortboxen; die Boxen sind Schätzungen
  von Tesseract und können knapp ausfallen.

### Dateiformate
- Unterstützt sind PDF, DOCX/DOCM/DOTX und XLSX/XLSM/XLTX. Makrohaltige Dateien werden geschwärzt,
  das Makroprojekt aber nur gemeldet (siehe unten). **Nicht unterstützt:** DOC/XLS (alte
  Binärformate) und verschlüsselte/passwortgeschützte Dateien (beide werden mit „Fehlgeschlagen“
  abgelehnt), XFA-Formulare in PDFs (nicht getestet).
- Eingebettete OLE-Objekte (z. B. eine Excel-Tabelle in Word) werden in DOCX entfernt; in XLSX
  werden sie **nur gemeldet** und nicht geprüft → Status höchstens „nicht vollständig überprüfbar“.
- Makros (`vbaProject.bin`) werden gemeldet, aber nicht analysiert.
- Excel: Formeln, die auf geschwärzte Zellen verweisen oder Fundstellen enthalten, werden durch ihre
  Werte ersetzt bzw. auf `#REF!` gesetzt (Hinweis „formula_conflict“). Berechnungen in der
  Ausgabedatei können sich dadurch ändern.
- Word: Die Änderungsverfolgung wird angenommen; gelöschter Text ist danach endgültig entfernt.
- Die Schwärzung ändert die Textlänge in Word/Excel nicht (Blockzeichen je Zeichen); bei
  `[GESCHWÄRZT]` kann sich der Zeilenumbruch verschieben.

### Technik
- **PyMuPDF ist auf 1.26.5 festgelegt.** Version 2.x verschiebt nach `apply_redactions`
  nachfolgenden Text sichtbar nach links (gemessen: 6,7 pt). Ein Regressionstest
  (`test_layout_not_shifted`) schlägt mit 2.x fehl.
- Die Qualitätskontrolle verwendet dieselbe Erkennung wie die Schwärzung. Sie findet zuverlässig
  zurückgebliebene **bekannte** Werte (auch roh in allen Dateiteilen), kann aber nicht entdecken,
  was die Erkennung grundsätzlich übersieht. „Vollständig geprüft“ bedeutet daher: *alles, was
  erkannt wurde, ist nachweislich entfernt, und alle Bereiche waren lesbar* – nicht, dass ein
  Mensch das Dokument nicht mehr durchsehen muss.
