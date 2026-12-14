"""Gemeinsame Logik für Word (DOCX) und Excel (XLSX)."""
from __future__ import annotations

import io
import logging
import re
from collections import defaultdict
from typing import Optional

from PIL import Image

from .. import ocr as ocrmod
from ..config import Config
from ..models import Finding, Location, Segment
from .base import ApplyResult, DocumentHandler, StructuralCheck
from .ooxml import NS, GroupSpec, OOXMLPackage, TextGroup, apply_spans, build_groups, localname, q

log = logging.getLogger(__name__)

RASTER = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff")
VECTOR = (".emf", ".wmf", ".svg", ".wdp", ".jxr")

LEAF_SPEC = GroupSpec(leaf_text=True)
EXTERNAL_REL_SPEC = GroupSpec(attrs=[(q("rel:Relationship"), "Target", "rel")],
                              attr_condition=lambda el, a: el.get("TargetMode") == "External")
REDACTED_URL = "https://geschwaerzt.invalid/"


class OfficeHandler(DocumentHandler):
    media_prefix = ""

    def __init__(self, data: bytes, config: Config):
        super().__init__(data, config)
        self.pkg = OOXMLPackage(data)
        self.groups: dict[str, TextGroup] = {}
        self.media_ocr: dict[str, ocrmod.OCRResult] = {}
        self._segments: Optional[list[Segment]] = None
        self.unverifiable: list[str] = []

    # --------------------------------------------------------------- abstrakte Hooks
    def part_specs(self) -> list[tuple[str, GroupSpec, str]]:
        """(Partname, Spezifikation, Bereichsbezeichnung)."""
        raise NotImplementedError

    def describe(self, g: TextGroup, area: str) -> tuple[Location, dict]:
        raise NotImplementedError

    def pre_apply(self, by_seg: dict[str, list[Finding]], result: ApplyResult) -> None:
        pass

    def post_apply(self, by_seg: dict[str, list[Finding]], result: ApplyResult) -> None:
        pass

    # --------------------------------------------------------------- Segmente
    def common_part_specs(self) -> list[tuple[str, GroupSpec, str]]:
        specs = []
        for name in self.pkg.names(r"docProps/(core|app|custom)\.xml"):
            specs.append((name, LEAF_SPEC, "Dokumenteigenschaften (Metadaten)"))
        for name in self.pkg.names(r"customXml/item\d+\.xml"):
            specs.append((name, LEAF_SPEC, "Benutzerdefinierte XML-Daten"))
        for name in self.pkg.names(r".*\.rels"):
            specs.append((name, EXTERNAL_REL_SPEC, "Externe Verknüpfungen/Hyperlinks"))
        return specs

    def segments(self) -> list[Segment]:
        if self._segments is not None:
            return self._segments
        segs: list[Segment] = []
        for part, spec, area in self.part_specs() + self.common_part_specs():
            root = self.pkg.xml(part)
            if root is None:
                continue
            for g in build_groups(part, root, spec):
                if not g.text.strip():
                    continue
                loc, ctx = self.describe(g, area)
                self.groups[g.id] = g
                segs.append(Segment(id=g.id, text=g.text, location=loc, context=ctx))
        segs.extend(self._media_segments())
        self._segments = segs
        return segs

    def _media_segments(self) -> list[Segment]:
        segs = []
        media = self.pkg.names(rf"{self.media_prefix}/media/.*") + self.pkg.names(rf"{self.media_prefix}/embeddings/.*\.(png|jpe?g|emf|wmf)")
        if not media:
            return segs
        if self.cfg.privacy.replace_embedded_images:
            self.issue("info", "images_replaced",
                       f"{len(media)} eingebettete Bilder werden durch neutrale Platzhalter ersetzt.")
            return segs
        ocr_ok = self.cfg.ocr.mode != "off" and ocrmod.tesseract_available()
        for name in media:
            low = name.lower()
            if low.endswith(VECTOR):
                self.unverifiable.append(f"Vektorgrafik {name.rsplit('/', 1)[-1]}")
                self.issue("warning", "vector_image_unverifiable",
                           f"Vektorgrafik ({name.rsplit('/', 1)[-1]}) kann nicht per OCR geprüft werden.", True)
                continue
            if not low.endswith(RASTER):
                continue
            try:
                img = Image.open(io.BytesIO(self.pkg.files[name]))
                img.load()
            except Exception:
                self.unverifiable.append(f"Bild {name.rsplit('/', 1)[-1]}")
                self.issue("warning", "image_unreadable", "Ein eingebettetes Bild konnte nicht gelesen werden.", True)
                continue
            if img.width < 40 or img.height < 16:
                continue  # Symbole/Linien
            if not ocr_ok:
                self.unverifiable.append(f"Bild {name.rsplit('/', 1)[-1]}")
                self.issue("warning", "image_not_ocr",
                           "Eingebettetes Bild nicht per OCR geprüft (OCR deaktiviert/nicht verfügbar).", True)
                continue
            try:
                res = ocrmod.ocr_image(img, self.cfg.ocr.language, self.cfg.ocr.min_word_confidence)
            except Exception:
                self.unverifiable.append(f"Bild {name.rsplit('/', 1)[-1]}")
                self.issue("warning", "ocr_failed", "OCR eines eingebetteten Bildes ist fehlgeschlagen.", True)
                continue
            if not res.quality_ok and not self.qc_mode:
                self.unverifiable.append(f"Bild {name.rsplit('/', 1)[-1]} (OCR-Qualität gering)")
                self.issue("warning", "ocr_low_quality",
                           "Bildinhalt nur eingeschränkt lesbar (z. B. Handschrift) – nicht vollständig prüfbar.", True)
            if res.text.strip():
                sid = f"media:{name}"
                self.media_ocr[sid] = res
                segs.append(Segment(id=sid, text=res.text,
                                    location=Location(sid, 0, 0, description=f"Eingebettetes Bild {name.rsplit('/', 1)[-1]} (OCR)",
                                                      part=name, area="Bild"),
                                    context={"ocr": True}))
        return segs

    def raw_texts(self) -> list[str]:
        return self.pkg.all_xml_strings()

    # --------------------------------------------------------------- Schwärzen
    def apply(self, findings: list[Finding]) -> ApplyResult:
        self.segments()
        style = self.cfg.privacy.replacement_style
        result = ApplyResult(data=b"")
        by_seg: dict[str, list[Finding]] = defaultdict(list)
        for f in findings:
            if f.will_redact:
                by_seg[f.location.segment_id].append(f)
        self.pre_apply(by_seg, result)
        for sid, fs in by_seg.items():
            if sid.startswith("media:"):
                continue
            g = self.groups.get(sid)
            if g is None:
                continue
            spans = merge_spans([(f.location.start, f.location.end) for f in fs])
            changed = apply_spans(g, spans, style, self.attr_replacer)
            if changed:
                self.pkg.touch(g.part)
                result.regions += len(spans)
                result.applied_ids.update(f.id for f in fs)
                self.on_group_changed(g, changed, fs, result)
        # Bilder
        for sid, fs in by_seg.items():
            if not sid.startswith("media:"):
                continue
            ocr = self.media_ocr.get(sid)
            name = sid[len("media:"):]
            if not ocr:
                continue
            boxes = []
            spans = merge_spans([(f.location.start, f.location.end) for f in fs])
            for s, e in spans:
                boxes.extend(ocr.boxes_for_span(s, e))
            if boxes:
                data, _ = ocrmod.redact_image_bytes(self.pkg.files[name], boxes)
                self.pkg.set_bytes(name, data)
                result.regions += len(spans)
                result.applied_ids.update(f.id for f in fs)
                result.actions.append({"action": "image_pixels_redacted", "count": len(boxes)})
        self.post_apply(by_seg, result)
        self._common_structural(result)
        result.data = self.pkg.save()
        return result

    def on_group_changed(self, g: TextGroup, changed, fs, result: ApplyResult) -> None:
        pass

    def attr_replacer(self, elem, attr, old):
        if elem.tag == q("rel:Relationship") and attr == "Target":
            return REDACTED_URL
        return None

    def _common_structural(self, result: ApplyResult) -> None:
        priv = self.cfg.privacy
        if priv.scrub_metadata:
            n = 0
            core = self.pkg.xml("docProps/core.xml")
            if core is not None:
                for tag in ("dc:creator", "cp:lastModifiedBy"):
                    for el in core.findall(q(tag)):
                        if el.text:
                            el.text = ""
                            n += 1
                self.pkg.touch("docProps/core.xml")
            app = self.pkg.xml("docProps/app.xml")
            if app is not None:
                for tag in ("Company", "Manager", "HyperlinkBase"):
                    for el in app.findall(f"{{{NS['ep']}}}{tag}"):
                        if el.text:
                            el.text = ""
                            n += 1
                self.pkg.touch("docProps/app.xml")
            # Autoren in allen Teilen (Kommentare, Änderungsverfolgung, Personenliste)
            for name in self.pkg.names(r"(word|xl)/.*\.xml"):
                root = self.pkg.xml(name)
                touched = False
                for el in root.iter():
                    if not isinstance(el.tag, str):
                        continue
                    for attr in list(el.attrib):
                        ln = attr.rsplit("}", 1)[-1]
                        if ln in ("displayName", "userId", "providerId") and localname(el.tag) != "person":
                            continue
                        if ln in ("author", "initials", "displayName", "userId", "providerId") and el.get(attr):
                            el.set(attr, "Autor" if ln in ("author", "displayName") else "")
                            touched = True
                            n += 1
                    if el.tag.rsplit("}", 1)[-1] == "presenceInfo":
                        el.getparent().remove(el)
                        touched = True
                if touched:
                    self.pkg.touch(name)
            result.actions.append({"action": "metadata_scrubbed", "count": n})
            # Vorschaubild entfernen (enthält ungeschwärzte erste Seite)
            for name in self.pkg.names(r"docProps/thumbnail\.\w+"):
                self.pkg.remove(name)
                self.pkg.remove_content_type_override(name)
                self.pkg.remove_relationship_targets(lambda t, n=name: t == n)
                result.actions.append({"action": "thumbnail_removed"})
            # EXIF/XMP aus Bildern
            for name in self.pkg.names(rf"{self.media_prefix}/media/.*\.(?i:jpe?g|png|tiff?)"):
                clean = ocrmod.strip_image_metadata(self.pkg.files[name])
                if clean:
                    self.pkg.set_bytes(name, clean)
        if priv.replace_embedded_images:
            for name in self.pkg.names(rf"{self.media_prefix}/media/.*"):
                data, _ = ocrmod.placeholder_image(self.pkg.files[name])
                self.pkg.set_bytes(name, data)
            result.actions.append({"action": "images_replaced"})

    # --------------------------------------------------------------- Prüfung
    def structural_checks(self) -> list[StructuralCheck]:
        checks = []
        priv = self.cfg.privacy
        if priv.scrub_metadata:
            core = self.pkg.xml("docProps/core.xml")
            leftovers = 0
            if core is not None:
                leftovers += sum(1 for tag in ("dc:creator", "cp:lastModifiedBy") for el in core.findall(q(tag))
                                 if el.text and el.text.strip())
            for name in self.pkg.names(r"(word|xl)/.*\.xml"):
                for el in self.pkg.xml(name).iter():
                    if isinstance(el.tag, str):
                        for attr, v in el.attrib.items():
                            ln = attr.rsplit("}", 1)[-1]
                            if (ln == "author" or (ln == "displayName" and localname(el.tag) == "person")) \
                                    and v not in ("", "Autor"):
                                leftovers += 1
            checks.append(StructuralCheck("Metadaten/Autoren entfernt", leftovers == 0,
                                          f"{leftovers} verbleibende Autorenangaben", leak=True))
            thumbs = self.pkg.names(r"docProps/thumbnail\.\w+")
            checks.append(StructuralCheck("Kein Vorschaubild", not thumbs, leak=True))
        emb = [n for n in self.pkg.names(rf"{self.media_prefix}/embeddings/.*") if not n.lower().endswith(RASTER + VECTOR)]
        checks.append(StructuralCheck("Keine nicht prüfbaren eingebetteten Objekte", not emb,
                                      f"{len(emb)} eingebettete Objekte (OLE/Dateien)"))
        vba = self.pkg.names(r".*vbaProject\.bin")
        checks.append(StructuralCheck("Keine Makros", not vba, "Makroprojekt vorhanden" if vba else ""))
        if self.unverifiable:
            checks.append(StructuralCheck("Bildinhalte prüfbar", False,
                                          f"{len(self.unverifiable)} Bildbereiche nicht vollständig prüfbar"))
        return checks


def merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def col_letter_to_index(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch.upper()) - 64)
    return n


def split_cell_ref(ref: str) -> tuple[str, int]:
    m = re.match(r"([A-Z]+)(\d+)", ref or "")
    return (m.group(1), int(m.group(2))) if m else ("", 0)
