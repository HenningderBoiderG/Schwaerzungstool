"""Ende-zu-Ende-Tests: Schwärzung + Nachweis, dass Originalinhalte nicht mehr extrahierbar sind."""
import hashlib
import io
import re
import zipfile

import pymupdf
import pytest
from docx import Document
from openpyxl import load_workbook

import fixtures as fx
from conftest import needs_ocr
from schwaerzer.config import Config
from schwaerzer.models import Category, Decision, Status
from schwaerzer.pipeline import analyze, process, redact, verify

SENSITIVE = ["Mustermann", "Musterfrau", "Becker", "Wagenbauer", "Schneider", "Lindenau", "Abelsen", "Jörgen", "Krüger",
             "Schmidt", "beispiel-gmbh", "example.org", "example.net", "12345678", "9876543", "3704", "0532 0130",
             "4455667", "998877", "5556667", fx.STEUER_ID, fx.SVNR, "77815", "03.03.1980", "12.03.1980", "Musterstraße",
             "10115", "1111 1111", "COBADEFF", "Weber"]


def all_zip_text(data: bytes) -> str:
    z = zipfile.ZipFile(io.BytesIO(data))
    return "\n".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist())


def leaks(haystack: str, needles=SENSITIVE) -> list[str]:
    return [n for n in needles if n in haystack]


# ============================================================================ DOCX
class TestDocx:
    @pytest.fixture(scope="class")
    def result(self, docx_bytes):
        return process(docx_bytes, "brief.docx", Config())

    def test_status_verified(self, result):
        an, res = result
        assert res.status == Status.VERIFIED, (res.qc, [i.message for i in res.issues])
        assert res.qc.passed

    def test_no_sensitive_value_anywhere_in_package(self, result):
        _, res = result
        assert leaks(all_zip_text(res.output_bytes)) == []

    def test_original_contained_values(self, docx_bytes):
        # Gegenprobe: das Testdokument enthält die Werte tatsächlich
        raw = all_zip_text(docx_bytes)
        for v in ["Mustermann", "Wagenbauer", "Lindenau", "Abelsen", "Schneider", "5556667", "example.org"]:
            assert v in raw

    def test_all_areas_covered(self, result):
        an, _ = result
        areas = {f.location.area for f in an.findings}
        for needed in ["Kopfzeile", "Fußzeile", "Fußnoten", "Haupttext – Tabelle", "Haupttext – Textfeld",
                       "Dokumenteigenschaften (Metadaten)", "Externe Verknüpfungen/Hyperlinks"]:
            assert any(a and a.startswith(needed) for a in areas), (needed, areas)

    def test_name_split_across_runs(self, result):
        an, _ = result
        assert any(f.text == "Erika Musterfrau" and f.location.area == "Haupttext" for f in an.findings)

    def test_document_valid_and_layout_text_kept(self, result):
        _, res = result
        d = Document(io.BytesIO(res.output_bytes))
        text = "\n".join(p.text for p in d.paragraphs)
        assert "Mit freundlichen Grüßen" in text and "Vertrieb" in text
        assert "█" in text
        # gleiche Länge (Layouterhalt)
        assert "wie besprochen hat ████ █████ ██████████ die Unterlagen geprüft." in text

    def test_tracked_changes_removed(self, result):
        _, res = result
        raw = zipfile.ZipFile(io.BytesIO(res.output_bytes)).read("word/document.xml").decode()
        assert "w:delText" not in raw and "<w:del " not in raw

    def test_metadata_scrubbed(self, result):
        _, res = result
        d = Document(io.BytesIO(res.output_bytes))
        assert d.core_properties.author == "" and d.core_properties.last_modified_by == ""

    def test_original_bytes_unchanged(self, docx_bytes):
        before = hashlib.sha256(docx_bytes).hexdigest()
        process(docx_bytes, "brief.docx", Config())
        assert hashlib.sha256(docx_bytes).hexdigest() == before

    def test_label_style_and_comment_removal(self, docx_bytes):
        cfg = Config()
        cfg.privacy.replacement_style = "label"
        cfg.privacy.remove_comments = True
        _, res = process(docx_bytes, "brief.docx", cfg)
        assert res.status == Status.VERIFIED
        raw = all_zip_text(res.output_bytes)
        assert "[GESCHWÄRZT]" in raw and leaks(raw) == []
        assert "Ist die IBAN korrekt" not in raw

    @needs_ocr
    def test_image_in_docx_is_pixel_redacted(self):
        _, res = process(fx.make_docx_with_image(), "bild.docx", Config())
        assert res.status == Status.VERIFIED
        from PIL import Image
        from schwaerzer.ocr import ocr_image
        z = zipfile.ZipFile(io.BytesIO(res.output_bytes))
        img = Image.open(io.BytesIO(z.read("word/media/image1.png")))
        text = ocr_image(img).text
        assert "Mustermann" not in text and "9876543" not in text

    def test_image_without_ocr_is_not_verified(self):
        cfg = Config()
        cfg.ocr.mode = "off"
        _, res = process(fx.make_docx_with_image(), "bild.docx", cfg)
        assert res.status == Status.PARTIAL


# ============================================================================ XLSX
class TestXlsx:
    @pytest.fixture(scope="class")
    def result(self, xlsx_bytes):
        return process(xlsx_bytes, "kunden.xlsx", Config())

    def test_status_verified(self, result):
        _, res = result
        assert res.status == Status.VERIFIED, (res.qc, [i.message for i in res.issues])

    def test_no_sensitive_value_anywhere(self, result):
        _, res = result
        assert leaks(all_zip_text(res.output_bytes)) == []

    def test_workbook_valid_formulas_kept(self, result):
        _, res = result
        wb = load_workbook(io.BytesIO(res.output_bytes))
        assert wb.sheetnames == ["Kunden", "Blatt2", "Auswertung"]
        assert wb["Auswertung"]["B2"].value == "=SUM(Kunden!F2:F4)"
        assert wb["Auswertung"]["B1"].value == "=Blatt2!B2"      # Bezug auf umbenanntes Blatt nachgezogen
        assert wb["Kunden"]["F6"].value == "=SUM(F2:F4)"
        assert wb["Kunden"]["F2"].value == 1200                  # Nicht-PII-Zahl unverändert
        assert wb["Blatt2"].sheet_state == "hidden"

    def test_numeric_phone_cell_converted(self, result):
        _, res = result
        wb = load_workbook(io.BytesIO(res.output_bytes))
        assert set(str(wb["Kunden"]["D3"].value)) == {"█"}

    def test_hidden_sheet_comment_header_processed(self, result):
        an, _ = result
        descs = " ".join(f.location.description for f in an.findings)
        assert "ausgeblendetes Blatt" in descs and "Kopf-/Fußzeile" in descs and "Blattname" in descs
        assert any(f.location.area == "Kommentare/Notizen" for f in an.findings)

    def test_formula_conflict_documented(self, result):
        _, res = result
        assert any(i.code == "formula_conflict" for i in res.issues)


# ============================================================================ PDF
def words(doc_bytes):
    d = pymupdf.open(stream=doc_bytes, filetype="pdf")
    return [(w[4], round(w[0], 1), round(w[1], 1), p.number) for p in d for w in p.get_text("words")]


class TestPdf:
    @pytest.fixture(scope="class")
    def result(self, pdf_bytes):
        return process(pdf_bytes, "brief.pdf", Config())

    def test_status(self, result):
        _, res = result
        expected = Status.VERIFIED if fx_tesseract() else Status.PARTIAL
        assert res.status == expected, (res.qc, [i.message for i in res.issues])

    def test_text_not_extractable(self, result):
        _, res = result
        d = pymupdf.open(stream=res.output_bytes, filetype="pdf")
        text = "\n".join(p.get_text("text") for p in d)
        raw = "\n".join(p.get_text("rawdict").__repr__() for p in d)
        assert leaks(text) == [] and leaks(raw) == []
        assert "Wagenbauer" not in text  # unsichtbarer Text (Render-Modus 3)

    def test_raw_file_bytes(self, result):
        _, res = result
        # dekomprimierte Rohdaten aller Objekte
        d = pymupdf.open(stream=res.output_bytes, filetype="pdf")
        chunks = []
        for x in range(1, d.xref_length()):
            try:
                chunks.append(d.xref_object(x))
                if d.xref_is_stream(x):
                    chunks.append(d.xref_stream(x).decode("latin-1", "ignore"))
            except Exception:
                pass
        assert leaks("\n".join(chunks), ["Mustermann", "Becker", "example.org", "Krüger", "Wagenbauer"]) == []

    def test_annotations_links_meta_toc_attachments(self, result):
        _, res = result
        d = pymupdf.open(stream=res.output_bytes, filetype="pdf")
        assert all(not (a.info.get("content") or "").count("Krüger") for p in d for a in p.annots())
        assert all("mailto" not in (l.get("uri") or "") for p in d for l in p.get_links())
        assert not any((d.metadata or {}).get(k) for k in ("author", "title", "subject"))
        assert "Mustermann" not in str(d.get_toc())
        assert d.embfile_count() == 0

    def test_layout_not_shifted(self, pdf_text_only):
        """Regressionstest: nicht geschwärzter Text bleibt exakt an seiner Position (PyMuPDF >= 1.27 verschob ihn)."""
        _, res = process(pdf_text_only, "brief.pdf", Config())
        before = {(w, p): (x, y) for w, x, y, p in words(pdf_text_only)}
        after = words(res.output_bytes)
        assert after
        for w, x, y, p in after:
            if (w, p) in before and w in ("um", "Rückmeldung", "ist", "erreichbar", "(BIC", "Anfrage.", "Grüßen"):
                bx, by = before[(w, p)]
                assert abs(bx - x) < 0.5 and abs(by - y) < 0.5, (w, (bx, by), (x, y))

    def test_rotated_page(self):
        data = fx.make_rotated_pdf()
        _, res = process(data, "rot.pdf", Config())
        text = pymupdf.open(stream=res.output_bytes, filetype="pdf")[0].get_text()
        assert "Musterfrau" not in text and "9876543" not in text
        assert "Diese Zeile bleibt lesbar." in text

    @needs_ocr
    def test_scanned_page_pixels_redacted(self, result):
        _, res = result
        from PIL import Image
        from schwaerzer.ocr import ocr_image
        d = pymupdf.open(stream=res.output_bytes, filetype="pdf")
        img = Image.open(io.BytesIO(d[1].get_pixmap(dpi=300).tobytes("png")))
        text = ocr_image(img).text
        assert "Vollmacht" in text                    # nicht-sensibler Inhalt bleibt
        assert "Weber" not in text and "9876543" not in text and "example.com" not in text

    def test_scanned_page_without_ocr_is_partial(self, pdf_bytes):
        cfg = Config()
        cfg.ocr.mode = "off"
        _, res = process(pdf_bytes, "brief.pdf", cfg)
        assert res.status == Status.PARTIAL
        assert any("Seite 2" in a for a in res.qc.unverifiable_areas)

    def test_incremental_update_history_removed(self):
        doc = pymupdf.open(stream=fx.make_pdf(False), filetype="pdf")
        buf = io.BytesIO(doc.tobytes())
        d2 = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
        d2[0].insert_text((72, 700), "Nachtrag ohne Namen", fontsize=9)
        out = io.BytesIO()
        d2.save(out, incremental=False)
        _, res = process(out.getvalue(), "x.pdf", Config())
        assert res.output_bytes.count(b"%%EOF") == 1

    def test_password_protected(self):
        doc = pymupdf.open(stream=fx.make_pdf(False), filetype="pdf")
        data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="geheim", owner_pw="geheim2")
        _, res = process(data, "geschuetzt.pdf", Config())
        assert res.status == Status.FAILED and "passwort" in res.error.lower()
        assert res.output_bytes is None


def fx_tesseract():
    from schwaerzer.ocr import tesseract_available
    return tesseract_available()
