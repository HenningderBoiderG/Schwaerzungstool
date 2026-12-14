"""Erzeugt synthetische Testdokumente. ALLE personenbezogenen Daten sind frei erfunden."""
from __future__ import annotations

import io
import zipfile

import pymupdf
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from lxml import etree
from openpyxl import Workbook
from openpyxl.comments import Comment
from PIL import Image, ImageDraw, ImageFont

from schwaerzer.detection.validators import icao_check_digit, svnr_check_digit

# Synthetische Werte -------------------------------------------------------------------------------
IBAN = "DE89 3704 0044 0532 0130 00"           # Standard-Beispiel-IBAN (gültige Prüfziffer)
IBAN2 = "DE02120300000000202051"               # öffentliches Beispiel (gültig)
CARD = "4111 1111 1111 1111"                   # Visa-Testnummer
EMAIL1 = "max.mustermann@beispiel-gmbh.de"
EMAIL2 = "erika.musterfrau@example.org"
PHONE1 = "+49 (0)30 12345678"
PHONE2 = "0171 9876543"
PHONE3 = "089/12 34 56-0"
SVNR_PREFIX = "12150380M12"
SVNR = SVNR_PREFIX + str(svnr_check_digit(SVNR_PREFIX))
IDCARD_PREFIX = "L01X00T47"
IDCARD = IDCARD_PREFIX + str(icao_check_digit(IDCARD_PREFIX))


def steuer_id() -> str:
    from schwaerzer.detection.validators import steuer_id_valid
    base = "8609574271"
    for d in "0123456789":
        if steuer_id_valid(base + d):
            return base + d
    raise RuntimeError("keine gültige Test-Steuer-ID")


STEUER_ID = steuer_id()

NAMES = ["Max Mustermann", "Erika Musterfrau", "Thomas Becker", "Jörg Schmidt-Wagenknecht", "Hans-Peter Krüger"]


def _font(size=34):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


def text_image(lines: list[str], size=(1400, 500)) -> bytes:
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    f = _font(40)
    y = 30
    for line in lines:
        d.text((40, y), line, fill="black", font=f)
        y += 70
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# DOCX ---------------------------------------------------------------------------------------------
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def make_docx() -> bytes:
    doc = Document()
    doc.core_properties.author = "Thomas Becker"
    doc.core_properties.last_modified_by = "Erika Musterfrau"
    doc.core_properties.title = "Schreiben an Herrn Mustermann"
    sec = doc.sections[0]
    sec.header.paragraphs[0].text = f"Beispiel GmbH · Ansprechpartner: Thomas Becker · Tel. {PHONE1}"
    sec.footer.paragraphs[0].text = f"Bankverbindung: IBAN {IBAN} · {EMAIL2}"

    doc.add_paragraph("Herrn\nDr. Max Mustermann\nMusterstraße 12a\n10115 Berlin")
    doc.add_paragraph("Sehr geehrter Herr Dr. Mustermann,")
    # Name auf mehrere Runs verteilt (unterschiedliche Formatierung)
    p = doc.add_paragraph("wie besprochen hat Frau ")
    r1 = p.add_run("Eri")
    r1.bold = True
    r2 = p.add_run("ka Muster")
    r2.italic = True
    p.add_run("frau die Unterlagen geprüft. Rückfragen bitte an ")
    p.add_run(EMAIL1)
    p.add_run(f" oder mobil {PHONE2}.")
    doc.add_paragraph(f"Ihre Steuer-ID {STEUER_ID} und SV-Nummer {SVNR} haben wir vermerkt. Geb. am 03.03.1980.")
    doc.add_paragraph("Kundennummer: KD-2024-77815")

    t = doc.add_table(rows=3, cols=3)
    for i, h in enumerate(["Vorname", "Nachname", "Telefon"]):
        t.cell(0, i).text = h
    t.cell(1, 0).text, t.cell(1, 1).text, t.cell(1, 2).text = "Jörgen", "Abelsen", "030 4455667"
    t.cell(2, 0).text, t.cell(2, 1).text, t.cell(2, 2).text = "Hans-Peter", "Krüger", "0221 998877"

    doc.add_paragraph("Mit freundlichen Grüßen")
    doc.add_paragraph("Thomas Becker\nVertrieb")

    body = doc.element.body
    # Textfeld (DrawingML / wps)
    tb_xml = f'''<w:p {nsdecls("w")} xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
      xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
      xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
      xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><w:r><mc:AlternateContent><mc:Choice Requires="wps">
      <w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
      <wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>0</wp:posOffset></wp:positionH>
      <wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV><wp:extent cx="2000000" cy="500000"/>
      <wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/><wp:docPr id="99" name="Textfeld 1" descr="Foto von Erika Musterfrau"/>
      <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr txBox="1"/>
      <wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2000000" cy="500000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr>
      <wps:txbx><w:txbxContent><w:p><w:r><w:t>Notiz: Rückruf an Frau Schneider, Tel. 0711 5556667</w:t></w:r></w:p></w:txbxContent></wps:txbx>
      <wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice></mc:AlternateContent></w:r></w:p>'''
    body.insert(len(body) - 1, parse_xml(tb_xml))
    # Änderungsverfolgung: gelöschter Text mit Namen + eingefügter Text
    tc_xml = f'''<w:p {nsdecls("w")}><w:r><w:t xml:space="preserve">Zuständig: </w:t></w:r>
      <w:del w:id="1" w:author="Erika Musterfrau" w:date="2024-01-01T00:00:00Z"><w:r><w:delText>Paul Wagenbauer</w:delText></w:r></w:del>
      <w:ins w:id="2" w:author="Erika Musterfrau" w:date="2024-01-01T00:00:00Z"><w:r><w:t>Team Vertrieb</w:t></w:r></w:ins></w:p>'''
    body.insert(len(body) - 1, parse_xml(tc_xml))
    # Hyperlink mit mailto
    rid = doc.part.relate_to(f"mailto:{EMAIL2}", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                             is_external=True)
    hl_xml = f'''<w:p {nsdecls("w", "r")}><w:r><w:t xml:space="preserve">Kontakt: </w:t></w:r><w:hyperlink r:id="{rid}">
      <w:r><w:t>E-Mail schreiben</w:t></w:r></w:hyperlink></w:p>'''
    body.insert(len(body) - 1, parse_xml(hl_xml))
    # Kommentar
    try:
        para = doc.add_paragraph("Bitte prüfen.")
        doc.add_comment(para.runs, text="Frage von Max Mustermann: Ist die IBAN korrekt?", author="Max Mustermann",
                        initials="MM")
    except Exception:
        pass
    buf = io.BytesIO()
    doc.save(buf)
    return _add_footnote(buf.getvalue())


def _add_footnote(data: bytes) -> bytes:
    """Fußnote manuell ergänzen (python-docx unterstützt keine Fußnoten)."""
    zin = zipfile.ZipFile(io.BytesIO(data))
    files = {n: zin.read(n) for n in zin.namelist()}
    footnotes = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes xmlns:w="{W}"><w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>
<w:footnote w:id="1"><w:p><w:r><w:t>Quelle: Gespräch mit Frau Dr. Petra Lindenau am 12.05.2024.</w:t></w:r></w:p></w:footnote></w:footnotes>'''
    files["word/footnotes.xml"] = footnotes.encode()
    ct = files["[Content_Types].xml"].decode()
    ct = ct.replace("</Types>", '<Override PartName="/word/footnotes.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/></Types>')
    files["[Content_Types].xml"] = ct.encode()
    rels = files["word/_rels/document.xml.rels"].decode()
    rels = rels.replace("</Relationships>", '<Relationship Id="rIdFn1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                        'relationships/footnotes" Target="footnotes.xml"/></Relationships>')
    files["word/_rels/document.xml.rels"] = rels.encode()
    doc = etree.fromstring(files["word/document.xml"])
    body = doc.find(f"{{{W}}}body")
    p = etree.SubElement(body, f"{{{W}}}p")
    r = etree.SubElement(p, f"{{{W}}}r")
    etree.SubElement(r, f"{{{W}}}t").text = "Siehe Fußnote"
    r2 = etree.SubElement(p, f"{{{W}}}r")
    fr = etree.SubElement(r2, f"{{{W}}}footnoteReference")
    fr.set(f"{{{W}}}id", "1")
    sect = body.find(f"{{{W}}}sectPr")
    if sect is not None:
        body.remove(sect)
        body.append(sect)
    files["word/document.xml"] = etree.tostring(doc, xml_declaration=True, encoding="UTF-8", standalone=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return out.getvalue()


def make_docx_with_image() -> bytes:
    doc = Document()
    doc.add_paragraph("Anlage: Visitenkarte")
    img = text_image(["Dr. Max Mustermann", "Tel. 0171 9876543", EMAIL1])
    doc.add_picture(io.BytesIO(img))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# XLSX ---------------------------------------------------------------------------------------------
def make_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Kunden"
    ws.append(["Vorname", "Nachname", "E-Mail", "Telefon", "IBAN", "Umsatz"])
    ws.append(["Max", "Mustermann", EMAIL1, "030 12345678", IBAN, 1200])
    ws.append(["Erika", "Musterfrau", EMAIL2, 4917198765432, IBAN2, 980])
    ws.append(["Jörgen", "Abelsen", "j.abelsen@example.net", "+49 221 998877", "", 50])
    ws["H1"] = "Notiz"
    ws["H2"] = "Rückruf durch Herrn Dr. Schmidt erbeten"
    ws["H2"].comment = Comment("Erledigt von Thomas Becker", "Thomas Becker")
    ws["F6"] = "=SUM(F2:F4)"
    ws["A8"] = '="Ansprechpartner: "&"Thomas Becker"'
    ws.row_dimensions[3].hidden = True
    ws.oddHeader.left.text = "Vertraulich – erstellt von Erika Musterfrau"
    ws.oddFooter.right.text = "Seite &P"
    hidden = wb.create_sheet("Max Mustermann")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "Geburtsdatum"
    hidden["B1"] = "12.03.1980"
    hidden["A2"] = "Steuer-ID"
    hidden["B2"] = STEUER_ID
    hidden["A3"] = "Anschrift"
    hidden["B3"] = "Musterstraße 12a, 10115 Berlin"
    ws2 = wb.create_sheet("Auswertung")
    ws2["A1"] = "Summe"
    ws2["B1"] = "='Max Mustermann'!B2"
    ws2["A2"] = "Umsatz"
    ws2["B2"] = "=SUM(Kunden!F2:F4)"
    wb.properties.creator = "Thomas Becker"
    wb.properties.lastModifiedBy = "Erika Musterfrau"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# PDF ----------------------------------------------------------------------------------------------
def make_pdf(scanned_page: bool = True) -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    y = 72
    lines = [
        "Beispiel GmbH | Musterweg 5 | 20095 Hamburg",
        "",
        "Herrn",
        "Dr. Max Mustermann",
        "Musterstraße 12a",
        "10115 Berlin",
        "",
        "Sehr geehrter Herr Dr. Mustermann,",
        "wir bitten Frau Schneider um Rückmeldung zu Ihrer Anfrage.",
        f"Der Ansprechpartner, Herr Dr. Schmidt, ist erreichbar unter {PHONE1}.",
        f"Bitte überweisen Sie auf IBAN {IBAN} (BIC COBADEFFXXX).",
        f"Kreditkarte {CARD}, E-Mail {EMAIL1}",
        "",
        "Mit freundlichen Grüßen",
        "Thomas Becker",
    ]
    for line in lines:
        p.insert_text((72, y), line, fontsize=11)
        y += 16
    # Zwei Spalten
    p.insert_text((72, 400), "Linke Spalte: Kundin Erika Musterfrau", fontsize=10)
    p.insert_text((330, 400), "Rechte Spalte: Fax 040 7654321", fontsize=10)
    # unsichtbarer Text (Render-Modus 3)
    p.insert_text((72, 450), "Interne Notiz: Paul Wagenbauer", fontsize=10, render_mode=3)
    # Anmerkung mit Namen
    a = p.add_text_annot((500, 72), "Bitte Rücksprache mit Herrn Krüger")
    a.set_info(title="Erika Musterfrau")
    a.update()
    p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 480, 300, 495), "uri": f"mailto:{EMAIL2}"})
    doc.set_metadata({"author": "Thomas Becker", "title": "Schreiben Mustermann", "subject": "Kunde Max Mustermann"})
    doc.set_toc([[1, "Anschreiben Herr Mustermann", 1]])
    doc.embfile_add("kontakt.txt", b"Max Mustermann, Tel 0171 9876543", filename="kontakt.txt")
    if scanned_page:
        p2 = doc.new_page()
        img = text_image(["Vollmacht", "Hiermit bevollmächtige ich Herrn Jonas Weber,",
                          "Telefon 0171 9876543, E-Mail jonas.weber@example.com"], size=(1700, 360))
        p2.insert_image(pymupdf.Rect(36, 72, 576, 72 + 540 * 360 / 1700), stream=img)
    return doc.tobytes()


def make_rotated_pdf() -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 100), "Ansprechpartnerin: Erika Musterfrau, Tel. 0171 9876543", fontsize=11)
    p.insert_text((72, 120), "Diese Zeile bleibt lesbar.", fontsize=11)
    p.set_rotation(90)
    return doc.tobytes()
