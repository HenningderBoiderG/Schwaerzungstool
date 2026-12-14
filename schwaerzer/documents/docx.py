"""Word (DOCX): Fließtext, Tabellen, Kopf-/Fußzeilen, Textfelder, Fuß-/Endnoten, Kommentare,
Änderungsverfolgung, Hyperlinks, Feldfunktionen, Alternativtexte, Diagramme, Metadaten, Bilder (OCR)."""
from __future__ import annotations

import re

from ..detection.patterns import label_category
from ..models import Location
from .base import ApplyResult, StructuralCheck
from .office import OfficeHandler
from .ooxml import GroupSpec, TextGroup, localname, q

W_TEXT_SPEC = GroupSpec(
    group_tags={q("w:p"), q("a:p"), q("c:pt"), q("c:tx")},
    text_tags={q("w:t"): "content", q("w:delText"): "deleted", q("w:instrText"): "instr", q("a:t"): "content",
               q("c:v"): "content"},
    break_tags={q("w:tab"): "\t", q("w:br"): "\n", q("w:cr"): "\n", q("a:br"): "\n", q("w:noBreakHyphen"): "-",
                q("w:ptab"): "\t"},
    attrs=[(q("w:fldSimple"), q("w:instr"), "instr"), (q("wp:docPr"), "descr", "alt"), (q("wp:docPr"), "title", "alt"),
           (q("pic:cNvPr"), "descr", "alt"), (q("pic:cNvPr"), "title", "alt"), (q("w:hyperlink"), q("w:tooltip"), "alt"),
           (q("w:listEntry"), q("w:val"), "form"), (q("w:default"), q("w:val"), "form"), (q("v:shape"), "alt", "alt"),
           (q("w:docVar"), q("w:val"), "var")],
    attr_condition=lambda el, a: not (localname(el.tag) == "default" and localname(el.getparent().tag) != "textInput"),
)
SETTINGS_SPEC = GroupSpec(attrs=[(q("w:docVar"), q("w:val"), "var")])

AREA_BY_PART = [
    (r"word/document\.xml", "Haupttext"), (r"word/header\d*\.xml", "Kopfzeile"), (r"word/footer\d*\.xml", "Fußzeile"),
    (r"word/footnotes\.xml", "Fußnoten"), (r"word/endnotes\.xml", "Endnoten"), (r"word/comments\.xml", "Kommentare"),
    (r"word/glossary/document\.xml", "Dokumentbausteine"), (r"word/charts/chart\d+\.xml", "Diagramm"),
    (r"word/diagrams/(data|drawing)\d+\.xml", "SmartArt"),
]
TRACK_REMOVE = {"del", "moveFrom", "rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "trPrChange", "tcPrChange",
                "tblGridChange", "numberingChange", "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart",
                "moveToRangeEnd", "cellDel", "cellIns", "cellMerge", "customXmlDelRangeStart", "customXmlDelRangeEnd",
                "customXmlInsRangeStart", "customXmlInsRangeEnd", "customXmlMoveFromRangeStart",
                "customXmlMoveFromRangeEnd", "customXmlMoveToRangeStart", "customXmlMoveToRangeEnd"}
TRACK_UNWRAP = {"ins", "moveTo"}


class DocxHandler(OfficeHandler):
    format_name = "DOCX"
    extensions = (".docx", ".docm", ".dotx")
    media_prefix = "word"

    def text_parts(self) -> list[str]:
        names = []
        for pat, _ in AREA_BY_PART:
            names.extend(self.pkg.names(pat))
        return names

    def part_specs(self):
        specs = []
        for pat, area in AREA_BY_PART:
            for name in self.pkg.names(pat):
                specs.append((name, W_TEXT_SPEC, area))
        for name in self.pkg.names(r"word/settings\.xml"):
            specs.append((name, SETTINGS_SPEC, "Dokumentvariablen"))
        if "word/document.xml" not in self.pkg.files:
            from .base import DocumentError
            raise DocumentError("corrupt", "Kein Word-Dokument (word/document.xml fehlt).")
        return specs

    def describe(self, g: TextGroup, area: str):
        sub = area
        ctx: dict = {}
        el = g.pieces[0].elem if g.pieces and g.pieces[0].elem is not None else g.elem
        anc = el
        names = set()
        while anc is not None:
            names.add(localname(anc.tag))
            anc = anc.getparent()
        if "txbxContent" in names:
            sub = f"{area} – Textfeld"
        elif "tbl" in names:
            sub = f"{area} – Tabelle"
        if "del" in names or "moveFrom" in names:
            sub += " (Änderungsverfolgung: gelöschter Text)"
        elif "ins" in names:
            sub += " (Änderungsverfolgung: eingefügter Text)"
        if g.cls == "instr":
            sub += " – Feldfunktion/Hyperlink"
        elif g.cls.startswith("attr:"):
            sub += " – Alternativtext/Attribut"
        # Tabellenkontext: Spaltenüberschrift und Zeilenbeschriftung
        tc = g.elem
        while tc is not None and tc.tag != q("w:tc"):
            tc = tc.getparent()
        if tc is not None and g.cls == "content":
            tr = tc.getparent()
            tbl = tr.getparent() if tr is not None else None
            if tr is not None and tbl is not None:
                cells = [c for c in tr if c.tag == q("w:tc")]
                col = cells.index(tc) if tc in cells else -1
                rows = [r for r in tbl if r.tag == q("w:tr")]
                if col > 0:
                    ctx["row_label"] = _cell_text(cells[0])
                if rows and rows[0] is not tr and col >= 0:
                    hdr_cells = [c for c in rows[0] if c.tag == q("w:tc")]
                    if col < len(hdr_cells):
                        ctx["column_header"] = _cell_text(hdr_cells[col])
                if label_category(_cell_text(tc)):
                    ctx = {}  # Beschriftungszelle selbst
        fname = g.part.rsplit("/", 1)[-1]
        loc = Location(segment_id=g.id, start=0, end=0, description=f"{sub} ({fname}, Abschnitt {g.index + 1})",
                       part=g.part, paragraph=g.index, area=sub)
        return loc, ctx

    # --------------------------------------------------------------- strukturelle Maßnahmen
    def pre_apply(self, by_seg, result: ApplyResult) -> None:
        priv = self.cfg.privacy
        if priv.accept_tracked_changes:
            n = 0
            for part in self.text_parts():
                root = self.pkg.xml(part)
                removed = False
                for el in list(root.iter()):
                    if not isinstance(el.tag, str) or not el.tag.startswith("{" + "http://schemas.openxmlformats.org/wordprocessingml/2006/main"):
                        continue
                    ln = localname(el.tag)
                    parent = el.getparent()
                    if parent is None:
                        continue
                    if ln in TRACK_REMOVE:
                        parent.remove(el)
                        n += 1
                        removed = True
                    elif ln in TRACK_UNWRAP and localname(parent.tag) not in ("rPr", "trPr", "tcPr", "pPr"):
                        idx = parent.index(el)
                        for child in list(el):
                            parent.insert(idx, child)
                            idx += 1
                        parent.remove(el)
                        n += 1
                        removed = True
                    elif ln in TRACK_UNWRAP:
                        parent.remove(el)  # Markierung eingefügter Absatzmarke
                        removed = True
                if removed:
                    self.pkg.touch(part)
            if n:
                result.actions.append({"action": "tracked_changes_accepted", "count": n})
        if priv.remove_comments:
            n = 0
            for part in self.text_parts():
                root = self.pkg.xml(part)
                touched = False
                for el in list(root.iter(q("w:commentRangeStart"), q("w:commentRangeEnd"))):
                    el.getparent().remove(el)
                    touched = True
                for ref in list(root.iter(q("w:commentReference"))):
                    run = ref.getparent()
                    if run is not None and run.getparent() is not None:
                        run.getparent().remove(run)
                        touched = True
                if touched:
                    self.pkg.touch(part)
            for name in self.pkg.names(r"word/comments(Extended|Ids|Extensible)?\.xml"):
                root = self.pkg.xml(name)
                n += len(root)
                for child in list(root):
                    root.remove(child)
                self.pkg.touch(name)
            result.actions.append({"action": "comments_removed", "count": n})
        if priv.remove_embedded_files:
            self._remove_embedded(result)

    def _remove_embedded(self, result: ApplyResult) -> None:
        n = 0
        for part in self.text_parts():
            root = self.pkg.xml(part)
            rels = self.pkg.relationships(part)
            touched = False
            targets = []
            for obj in list(root.iter(q("w:object"), q("w:altChunk"))):
                for el in obj.iter():
                    rid = el.get(q("r:id"))
                    if rid and rid in rels and ("oleObject" in rels[rid][0] or "package" in rels[rid][0]
                                                or "aFChunk" in rels[rid][0]):
                        targets.append(rels[rid][1])
                rid = obj.get(q("r:id"))
                if rid and rid in rels:
                    targets.append(rels[rid][1])
                parent = obj.getparent()
                parent.remove(obj)
                touched = True
                n += 1
            if touched:
                self.pkg.touch(part)
            for t in targets:
                self.pkg.remove(t)
                self.pkg.remove_content_type_override(t)
                self.pkg.remove_relationship_targets(lambda x, t=t: x == t)
        # verwaiste Einbettungen
        for name in self.pkg.names(r"word/embeddings/.*"):
            if not name.lower().endswith((".png", ".jpg", ".jpeg", ".emf", ".wmf")):
                self.pkg.remove(name)
                self.pkg.remove_content_type_override(name)
                self.pkg.remove_relationship_targets(lambda x, t=name: x == t)
                n += 1
        if n:
            result.actions.append({"action": "embedded_objects_removed", "count": n})

    def structural_checks(self) -> list[StructuralCheck]:
        checks = super().structural_checks()
        if self.cfg.privacy.accept_tracked_changes:
            left = 0
            for part in self.text_parts():
                root = self.pkg.xml(part)
                left += sum(1 for _ in root.iter(q("w:del"), q("w:delText"), q("w:moveFrom")))
            checks.append(StructuralCheck("Keine Änderungsverfolgung (gelöschter Text) mehr vorhanden", left == 0,
                                          f"{left} verbleibende Löschmarkierungen", leak=True))
        if self.cfg.privacy.remove_comments:
            c = self.pkg.xml("word/comments.xml")
            left = len(c) if c is not None else 0
            checks.append(StructuralCheck("Kommentare entfernt", left == 0, f"{left} verbleibende Kommentare", leak=True))
        return checks


def _cell_text(tc) -> str:
    return re.sub(r"\s+", " ", "".join(t.text or "" for t in tc.iter(q("w:t")))).strip()
