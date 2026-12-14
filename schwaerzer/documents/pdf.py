"""PDF: echte Redaktion mit PyMuPDF (Text wird aus dem Inhaltsstrom entfernt, Bildpixel überschrieben).

Erfasst: Seitentext (auch unsichtbarer Text, Text außerhalb des sichtbaren Bereichs, OCR-Textebenen),
gescannte Seiten und Bilder (OCR mit Tesseract), Anmerkungen/Kommentare, Formularfelder, Links,
Lesezeichen, Metadaten (Info + XMP), eingebettete Dateien, JavaScript, Vorschaubilder.
"""
from __future__ import annotations

import io
import logging
import re
from collections import defaultdict

import pymupdf
from PIL import Image

from .. import ocr as ocrmod
from ..models import Finding, Location, Segment
from .base import ApplyResult, DocumentError, DocumentHandler, StructuralCheck, redact_string

log = logging.getLogger(__name__)

TEXT_FLAGS = (pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_IGNORE_ACTUALTEXT)
META_KEYS = ("title", "author", "subject", "keywords", "creator", "producer")


class PdfHandler(DocumentHandler):
    format_name = "PDF"
    extensions = (".pdf",)

    def __init__(self, data: bytes, config):
        super().__init__(data, config)
        try:
            self.doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise DocumentError("corrupt", "Die PDF-Datei ist beschädigt oder kein gültiges PDF.") from exc
        if self.doc.needs_pass:
            raise DocumentError("password", "Die PDF-Datei ist passwortgeschützt. Bitte Schutz entfernen und erneut hochladen.")
        if self.doc.page_count == 0:
            raise DocumentError("corrupt", "Die PDF-Datei enthält keine Seiten.")
        self.page_chars: dict[str, list] = {}        # segment id -> Zeichenrechtecke (None = Trenner)
        self.ocr_results: dict[str, tuple[int, ocrmod.OCRResult, float]] = {}
        self.unverifiable: list[str] = []
        self._segments = None

    # ---------------------------------------------------------------- Segmente
    def segments(self) -> list[Segment]:
        if self._segments is not None:
            return self._segments
        segs: list[Segment] = []
        ocr_on = self.cfg.ocr.mode != "off"
        ocr_ok = ocr_on and ocrmod.tesseract_available()
        if ocr_on and not ocr_ok:
            self.issue("warning", "ocr_unavailable", "Tesseract-OCR ist nicht verfügbar – Bildinhalte können nicht geprüft werden.")
        for pno in range(self.doc.page_count):
            page = self.doc[pno]
            text, rects = self._page_text(page)
            sid = f"page:{pno}"
            if text.strip():
                self.page_chars[sid] = rects
                segs.append(Segment(sid, text, Location(sid, 0, 0, description=f"Seite {pno + 1}", page=pno + 1,
                                                        area="Seitentext")))
            bad = text.count("�")
            if bad > 5 and bad > 0.05 * max(1, len(text.strip())):
                self.unverifiable.append(f"Seite {pno + 1}: Text ohne Unicode-Zuordnung")
                self.issue("warning", "unmapped_glyphs",
                           f"Seite {pno + 1}: Teile des Textes haben keine lesbare Zeichenzuordnung – nicht vollständig prüfbar.", True)
            needs_ocr, reason = self._needs_ocr(page, text)
            if needs_ocr:
                if not ocr_ok:
                    self.unverifiable.append(f"Seite {pno + 1}: {reason}")
                    self.issue("warning", "page_not_ocr",
                               f"Seite {pno + 1}: {reason} – ohne OCR nicht prüfbar.", True)
                else:
                    seg = self._ocr_page(page, pno, reason)
                    if seg:
                        segs.append(seg)
            segs.extend(self._annot_segments(page, pno))
            segs.extend(self._widget_segments(page, pno))
            for i, link in enumerate(page.get_links()):
                uri = link.get("uri") or link.get("file") or ""
                if uri:
                    lid = f"link:{pno}:{i}"
                    segs.append(Segment(lid, uri, Location(lid, 0, 0, description=f"Seite {pno + 1}, Link", page=pno + 1,
                                                           area="Link")))
        for i, entry in enumerate(self.doc.get_toc(simple=False)):
            title = entry[1] or ""
            if title.strip():
                tid = f"toc:{i}"
                segs.append(Segment(tid, title, Location(tid, 0, 0, description=f"Lesezeichen {i + 1}", area="Lesezeichen")))
        meta = self.doc.metadata or {}
        for key in META_KEYS:
            val = meta.get(key) or ""
            if val.strip():
                mid = f"meta:{key}"
                segs.append(Segment(mid, val, Location(mid, 0, 0, description=f"Metadaten ({key})", area="Metadaten")))
        xmp = self.doc.get_xml_metadata() or ""
        if xmp.strip():
            txt = re.sub(r"<[^>]+>", " ", xmp)
            txt = re.sub(r"[ \t]+", " ", txt)
            segs.append(Segment("meta:xmp", txt, Location("meta:xmp", 0, 0, description="XMP-Metadaten", area="Metadaten")))
        for name in self.doc.embfile_names():
            info = self.doc.embfile_info(name)
            eid = f"emb:{name}"
            label = " ".join(str(info.get(k, "")) for k in ("filename", "ufilename", "description"))
            segs.append(Segment(eid, label, Location(eid, 0, 0, description="Eingebettete Datei", area="Anhang"),
                                redactable=self.cfg.privacy.remove_embedded_files))
            if not self.cfg.privacy.remove_embedded_files:
                self.unverifiable.append("Eingebettete Datei")
                self.issue("warning", "embedded_file", "PDF enthält eingebettete Dateien, deren Inhalt nicht geprüft wird.", True)
        self._segments = segs
        return segs

    def _page_text(self, page) -> tuple[str, list]:
        raw = page.get_text("rawdict", flags=TEXT_FLAGS)
        parts: list[str] = []
        rects: list = []
        for block in raw.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    for ch in span.get("chars", []):
                        c = ch.get("c", "")
                        if not c:
                            continue
                        parts.append(c)
                        rects.append(tuple(ch["bbox"]))
                        for _ in range(len(c) - 1):  # (Ligaturen werden ohne PRESERVE_LIGATURES ohnehin aufgelöst)
                            rects.append(tuple(ch["bbox"]))
                parts.append("\n")
                rects.append(None)
            parts.append("\n")
            rects.append(None)
        return "".join(parts), rects

    def _needs_ocr(self, page, text: str) -> tuple[bool, str]:
        if self.cfg.ocr.mode == "always":
            return True, "vollständige OCR-Prüfung"
        infos = page.get_image_info()
        page_area = abs(page.rect)
        img_area = 0.0
        for inf in infos:
            r = pymupdf.Rect(inf["bbox"]) & page.rect
            if not r.is_empty and r.width > 20 and r.height > 10:
                img_area += abs(r)
        if len(text.strip()) < self.cfg.ocr.min_text_chars:
            if img_area > 0 or page.get_drawings():
                return True, "Seite ohne Textebene (Scan/Bild)"
            return False, ""
        if img_area > 0.03 * page_area:
            return True, "Seite enthält Bilder"
        return False, ""

    def _ocr_page(self, page, pno: int, reason: str):
        dpi = self.cfg.ocr.dpi
        try:
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            res = ocrmod.ocr_image(img, self.cfg.ocr.language, self.cfg.ocr.min_word_confidence)
        except Exception:
            self.unverifiable.append(f"Seite {pno + 1}: OCR fehlgeschlagen")
            self.issue("warning", "ocr_failed", f"Seite {pno + 1}: OCR fehlgeschlagen – nicht prüfbar.", True)
            return None
        if not res.quality_ok and not self.qc_mode:
            self.unverifiable.append(f"Seite {pno + 1}: geringe OCR-Qualität")
            self.issue("warning", "ocr_low_quality",
                       f"Seite {pno + 1}: Bildinhalt nur eingeschränkt lesbar (z. B. Handschrift) – nicht vollständig prüfbar.", True)
        if not res.text.strip():
            return None
        sid = f"ocr:{pno}"
        self.ocr_results[sid] = (pno, res, 72.0 / dpi)
        return Segment(sid, res.text, Location(sid, 0, 0, description=f"Seite {pno + 1} (OCR: {reason})", page=pno + 1,
                                               area="OCR"), context={"ocr": True})

    def _annot_segments(self, page, pno: int) -> list[Segment]:
        segs = []
        for annot in page.annots() or []:
            info = annot.info or {}
            text = "\n".join(v for v in (info.get("content", ""), info.get("subject", ""), info.get("title", "")) if v)
            if annot.type[0] == pymupdf.PDF_ANNOT_FREE_TEXT:
                try:
                    text += "\n" + page.get_textbox(annot.rect)
                except Exception:
                    pass
            if text.strip():
                aid = f"annot:{pno}:{annot.xref}"
                segs.append(Segment(aid, text, Location(aid, 0, 0, description=f"Seite {pno + 1}, Anmerkung ({annot.type[1]})",
                                                        page=pno + 1, area="Anmerkung")))
            if annot.type[0] == pymupdf.PDF_ANNOT_FILE_ATTACHMENT and not self.cfg.privacy.remove_embedded_files:
                self.unverifiable.append(f"Seite {pno + 1}: Dateianhang")
                self.issue("warning", "attachment", f"Seite {pno + 1}: Dateianhang-Anmerkung nicht prüfbar.", True)
        return segs

    def _widget_segments(self, page, pno: int) -> list[Segment]:
        segs = []
        for w in page.widgets() or []:
            val = w.field_value
            if isinstance(val, str) and val.strip() and val not in ("Off", "Yes"):
                wid = f"widget:{pno}:{w.xref}"
                segs.append(Segment(wid, val, Location(wid, 0, 0, description=f"Seite {pno + 1}, Formularfeld", page=pno + 1,
                                                       area="Formularfeld"),
                                    context={"label": w.field_label or w.field_name or ""}))
        return segs

    def raw_texts(self) -> list[str]:
        out = []
        for page in self.doc:
            out.append(page.get_text("text", flags=TEXT_FLAGS))
            try:
                for xref in page.get_contents():
                    out.append(self.doc.xref_stream(xref).decode("latin-1", "ignore"))
            except Exception:
                pass
        return out

    # ---------------------------------------------------------------- OCR-Duplikate
    def _finding_rects(self, f: Finding) -> list[pymupdf.Rect]:
        sid = f.location.segment_id
        if sid in self.page_chars:
            return _line_rects(self.page_chars[sid][f.location.start:f.location.end])
        if sid in self.ocr_results:
            pno, res, scale = self.ocr_results[sid]
            page = self.doc[pno]
            out = []
            for (x0, y0, x1, y1) in res.boxes_for_span(f.location.start, f.location.end):
                r = pymupdf.Rect(x0 * scale, y0 * scale, x1 * scale, y1 * scale)
                if page.rotation:
                    r = r * page.derotation_matrix
                out.append(r)
            return out
        return []

    def postprocess_findings(self, findings: list[Finding]) -> list[Finding]:
        """OCR-Treffer, die bereits über die Textebene erfasst sind, nicht doppelt zählen."""
        text_rects: dict[int, list[pymupdf.Rect]] = defaultdict(list)
        for f in findings:
            if f.location.segment_id.startswith("page:"):
                text_rects[f.location.page].extend(self._finding_rects(f))
        out = []
        for f in findings:
            if f.location.segment_id.startswith("ocr:"):
                rs = self._finding_rects(f)
                if rs and all(any(abs(r & t) >= 0.5 * abs(r) for t in text_rects[f.location.page]) for r in rs):
                    continue
            out.append(f)
        return out

    # ---------------------------------------------------------------- Schwärzen
    def apply(self, findings: list[Finding]) -> ApplyResult:
        self.segments()
        result = ApplyResult(data=b"")
        style = self.cfg.privacy.replacement_style
        by_seg: dict[str, list[Finding]] = defaultdict(list)
        for f in findings:
            if f.will_redact:
                by_seg[f.location.segment_id].append(f)
        pages_with_redactions: set[int] = set()
        toc = self.doc.get_toc(simple=False)
        toc_changed = False
        meta = dict(self.doc.metadata or {})
        meta_changed = False
        for sid, fs in by_seg.items():
            kind = sid.split(":", 1)[0]
            spans = _merge([(f.location.start, f.location.end) for f in fs])
            if kind in ("page", "ocr"):
                pno = int(sid.split(":")[1])
                page = self.doc[pno]
                n = 0
                for f in fs:
                    for r in self._finding_rects(f):
                        if r.is_empty:
                            continue
                        page.add_redact_annot(r, fill=(0, 0, 0))
                        n += 1
                if n:
                    pages_with_redactions.add(pno)
                    result.applied_ids.update(f.id for f in fs)
                    result.regions += len(spans)
            elif kind == "annot":
                _, pno, xref = sid.split(":")
                page = self.doc[int(pno)]
                annot = page.load_annot(int(xref))
                if annot is not None:
                    page.delete_annot(annot)
                    result.applied_ids.update(f.id for f in fs)
                    result.regions += 1
                    result.actions.append({"action": "annotation_deleted"})
            elif kind == "widget":
                _, pno, xref = sid.split(":")
                page = self.doc[int(pno)]
                for w in page.widgets() or []:
                    if w.xref == int(xref):
                        w.field_value = redact_string(str(w.field_value), spans, style)
                        w.update()
                        result.applied_ids.update(f.id for f in fs)
                        result.regions += len(spans)
            elif kind == "link":
                _, pno, idx = sid.split(":")
                page = self.doc[int(pno)]
                links = page.get_links()
                if int(idx) < len(links):
                    page.delete_link(links[int(idx)])
                    result.applied_ids.update(f.id for f in fs)
                    result.regions += 1
            elif kind == "toc":
                i = int(sid.split(":")[1])
                toc[i][1] = redact_string(toc[i][1], spans, style)
                toc_changed = True
                result.applied_ids.update(f.id for f in fs)
                result.regions += len(spans)
            elif kind == "meta":
                key = sid.split(":", 1)[1]
                if key in META_KEYS:
                    meta[key] = redact_string(meta.get(key) or "", spans, style)
                    meta_changed = True
                    result.applied_ids.update(f.id for f in fs)
                    result.regions += len(spans)
                elif key == "xmp":
                    self.doc.del_xml_metadata()
                    result.applied_ids.update(f.id for f in fs)
            elif kind == "emb":
                if self.cfg.privacy.remove_embedded_files:
                    result.applied_ids.update(f.id for f in fs)  # wird unten entfernt

        for pno in sorted(pages_with_redactions):
            page = self.doc[pno]
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        if toc_changed:
            self.doc.set_toc(toc)
        priv = self.cfg.privacy
        if priv.scrub_metadata:
            self.doc.set_metadata({})
            self.doc.del_xml_metadata()
            for page in self.doc:
                for annot in page.annots() or []:
                    info = annot.info or {}
                    if info.get("title"):
                        annot.set_info(title="")
                        annot.update()
            result.actions.append({"action": "metadata_scrubbed"})
        elif meta_changed:
            self.doc.set_metadata({k: v for k, v in meta.items() if k in META_KEYS})
        if priv.remove_embedded_files:
            names = self.doc.embfile_names()
            for name in names:
                self.doc.embfile_del(name)
            n_att = 0
            for page in self.doc:
                for annot in list(page.annots(types=[pymupdf.PDF_ANNOT_FILE_ATTACHMENT]) or []):
                    page.delete_annot(annot)
                    n_att += 1
            if names or n_att:
                result.actions.append({"action": "embedded_files_removed", "count": len(names) + n_att})
        try:
            self.doc.scrub(attached_files=priv.remove_embedded_files, clean_pages=True,
                           embedded_files=priv.remove_embedded_files, hidden_text=False, javascript=True,
                           metadata=priv.scrub_metadata, redactions=False, redact_images=0, remove_links=False,
                           reset_fields=False, reset_responses=True, thumbnails=True,
                           xml_metadata=priv.scrub_metadata)
        except Exception:
            self.issue("warning", "scrub_partial", "Bereinigung (JavaScript/Vorschaubilder) nicht vollständig möglich.", True)
        # vollständig neu schreiben: keine inkrementellen Updates/alten Objekte
        result.data = self.doc.tobytes(garbage=4, deflate=True, clean=True, encryption=pymupdf.PDF_ENCRYPT_NONE)
        return result

    # ---------------------------------------------------------------- Prüfung
    def structural_checks(self) -> list[StructuralCheck]:
        checks = []
        redact_left = sum(1 for p in self.doc for a in (p.annots() or []) if a.type[0] == pymupdf.PDF_ANNOT_REDACT)
        checks.append(StructuralCheck("Keine unangewendeten Schwärzungsannotationen", redact_left == 0,
                                      f"{redact_left} offene Redaktionsannotationen", leak=True))
        if self.cfg.privacy.scrub_metadata:
            meta = self.doc.metadata or {}
            left = [k for k in META_KEYS if (meta.get(k) or "").strip()]
            xmp = (self.doc.get_xml_metadata() or "").strip()
            checks.append(StructuralCheck("Metadaten (Info/XMP) entfernt", not left and not xmp,
                                          f"{len(left)} Info-Felder, XMP {'vorhanden' if xmp else 'leer'}", leak=True))
        if self.cfg.privacy.remove_embedded_files:
            checks.append(StructuralCheck("Keine eingebetteten Dateien", self.doc.embfile_count() == 0,
                                          f"{self.doc.embfile_count()} eingebettete Dateien", leak=True))
        js = 0
        for xref in range(1, self.doc.xref_length()):
            try:
                obj = self.doc.xref_object(xref, compressed=True)
            except Exception:
                continue
            if "/JavaScript" in obj or "/JS" in obj:
                js += 1
        checks.append(StructuralCheck("Kein JavaScript", js == 0, f"{js} Objekte mit JavaScript"))
        eofs = self.data.count(b"%%EOF")
        checks.append(StructuralCheck("Keine früheren Dokumentversionen (inkrementelle Updates)", eofs <= 1,
                                      f"{eofs} Dateiende-Marker", leak=True))
        if self.unverifiable:
            checks.append(StructuralCheck("Alle Seiteninhalte prüfbar", False,
                                          f"{len(self.unverifiable)} nicht vollständig prüfbare Bereiche"))
        return checks


def _merge(spans):
    out: list[list[int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(a, b) for a, b in out]


def _line_rects(rects) -> list[pymupdf.Rect]:
    """Zeichenrechtecke je Textzeile vereinigen (Zeilenenden sind als None markiert);
    vertikal leicht einrücken, damit Nachbarzeilen unberührt bleiben."""
    out: list[pymupdf.Rect] = []
    cur = None
    for r in list(rects) + [None]:
        if r is None:
            if cur is not None:
                out.append(cur)
                cur = None
            continue
        rr = pymupdf.Rect(r)
        if rr.is_infinite or rr.width <= 0:
            continue
        cur = pymupdf.Rect(rr) if cur is None else cur | rr
    res = []
    for r in out:
        h = r.height
        res.append(pymupdf.Rect(r.x0 + 0.3, r.y0 + h * 0.12, r.x1 - 0.3, r.y1 - h * 0.12))
    return res
