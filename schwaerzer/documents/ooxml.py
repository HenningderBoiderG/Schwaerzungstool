"""Generische OOXML-Verarbeitung (Word/Excel) auf XML-Ebene.

Warum XML-Ebene statt nur python-docx/openpyxl?
* python-docx erreicht keine Fußnoten, Kommentare, Textfelder, Änderungsverfolgung vollständig;
  openpyxl verwirft beim Speichern u. a. Bilder, Diagramme und Pivot-Caches.
* Auf XML-Ebene werden *alle* Teile der Datei gesehen und unverändert erhalten, außer den
  gezielt geschwärzten Textstellen.

Kernidee "TextGroup": Ein logischer Textbereich (Word-Absatz, Excel-Zelle, Shared String …)
wird aus mehreren Text-Knoten (Runs) zusammengesetzt. Jeder Zeichenoffset ist über "Pieces"
eindeutig auf (Element, Attribut, lokaler Offset) zurückführbar. Dadurch werden auch Namen
erkannt, die über mehrere Formatierungs-Runs verteilt sind, und exakt dort geschwärzt.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from lxml import etree

from .base import DocumentError, redact_string

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
    "w15": "http://schemas.microsoft.com/office/word/2012/wordml",
    "o": "urn:schemas-microsoft-com:office:office",
    "v": "urn:schemas-microsoft-com:vml",
    "tc": "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
}
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
MAX_UNCOMPRESSED = 800 * 1024 * 1024  # Schutz vor Zip-Bomben


def q(prefix_tag: str) -> str:
    prefix, tag = prefix_tag.split(":")
    return f"{{{NS[prefix]}}}{tag}"


def localname(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, remove_blank_text=False)


@dataclass
class Piece:
    start: int
    end: int
    elem: Optional[etree._Element]   # None = virtuelles Trennzeichen
    attr: Optional[str] = None       # None = elem.text
    local_start: int = 0


@dataclass
class TextGroup:
    id: str
    part: str
    cls: str
    text: str
    pieces: list[Piece]
    elem: etree._Element
    index: int
    meta: dict = field(default_factory=dict)


Splitter = Callable[[str], list[tuple[int, int, Optional[str]]]]


@dataclass
class GroupSpec:
    group_tags: set[str] = field(default_factory=set)
    text_tags: dict[str, str] = field(default_factory=dict)      # tag -> Klasse
    break_tags: dict[str, str] = field(default_factory=dict)     # tag -> virtuelles Zeichen
    attrs: list[tuple[str, str, str]] = field(default_factory=list)  # (tag, attr, Klasse)
    leaf_text: bool = False                                      # jedes Blattelement mit Text = Gruppe
    skip: Optional[Callable[[etree._Element], bool]] = None
    attr_condition: Optional[Callable[[etree._Element, str], bool]] = None
    splitters: dict[str, Splitter] = field(default_factory=dict)


class OOXMLPackage:
    def __init__(self, data: bytes):
        if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            raise DocumentError("encrypted_or_legacy",
                                "Die Datei ist passwortgeschützt/verschlüsselt oder im alten Binärformat (.doc/.xls). "
                                "Bitte Schutz entfernen bzw. als DOCX/XLSX speichern.")
        try:
            self.zip_in = zipfile.ZipFile(io.BytesIO(data))
            infos = self.zip_in.infolist()
        except zipfile.BadZipFile as exc:
            raise DocumentError("corrupt", "Die Datei ist beschädigt oder kein gültiges Office-Dokument.") from exc
        total = sum(i.file_size for i in infos)
        if total > MAX_UNCOMPRESSED:
            raise DocumentError("too_large", "Die Datei ist entpackt zu groß (Schutz vor Zip-Bomben).")
        self.order = [i.filename for i in infos]
        self.files: dict[str, bytes] = {}
        for i in infos:
            try:
                self.files[i.filename] = self.zip_in.read(i.filename)
            except Exception as exc:
                raise DocumentError("corrupt", "Ein Bestandteil der Datei ist beschädigt.") from exc
        self.trees: dict[str, etree._Element] = {}
        self.dirty: set[str] = set()
        if "[Content_Types].xml" not in self.files:
            raise DocumentError("corrupt", "Die Datei ist kein gültiges Office-Open-XML-Dokument.")

    # ---------------------------------------------------------------- Zugriff
    def names(self, pattern: str = ".*") -> list[str]:
        rx = re.compile(pattern)
        return [n for n in self.order if n in self.files and rx.fullmatch(n)]

    def is_xml(self, name: str) -> bool:
        return name.endswith((".xml", ".rels", ".vml")) or name == "[Content_Types].xml"

    def xml(self, name: str) -> Optional[etree._Element]:
        if name not in self.files:
            return None
        if name not in self.trees:
            try:
                self.trees[name] = etree.fromstring(self.files[name], _PARSER)
            except etree.XMLSyntaxError as exc:
                raise DocumentError("corrupt", f"XML-Bestandteil {name} ist beschädigt.") from exc
        return self.trees[name]

    def touch(self, name: str) -> None:
        self.dirty.add(name)

    def set_bytes(self, name: str, data: bytes) -> None:
        self.files[name] = data
        self.trees.pop(name, None)
        self.dirty.discard(name)
        if name not in self.order:
            self.order.append(name)

    def remove(self, name: str) -> None:
        self.files.pop(name, None)
        self.trees.pop(name, None)
        self.dirty.discard(name)

    @staticmethod
    def rels_name(part: str) -> str:
        d, _, f = part.rpartition("/")
        return f"{d}/_rels/{f}.rels" if d else f"_rels/{f}.rels"

    def relationships(self, part: str) -> dict[str, tuple[str, str, str]]:
        """rId -> (Type, Target aufgelöst, TargetMode)."""
        root = self.xml(self.rels_name(part))
        out = {}
        if root is None:
            return out
        base = part.rpartition("/")[0]
        for rel in root.findall(q("rel:Relationship")):
            target = rel.get("Target", "")
            mode = rel.get("TargetMode", "Internal")
            if mode != "External":
                target = resolve_path(base, target)
            out[rel.get("Id")] = (rel.get("Type", ""), target, mode)
        return out

    def remove_relationship_targets(self, target_pred: Callable[[str], bool]) -> list[str]:
        """Entfernt Beziehungen (in allen .rels), deren aufgelöstes Ziel target_pred erfüllt."""
        removed_ids = []
        for rname in self.names(r".*\.rels"):
            root = self.xml(rname)
            if root is None:
                continue
            src = rname.replace("_rels/", "").removesuffix(".rels")
            base = src.rpartition("/")[0]
            for rel in list(root.findall(q("rel:Relationship"))):
                if rel.get("TargetMode") == "External":
                    continue
                if target_pred(resolve_path(base, rel.get("Target", ""))):
                    root.remove(rel)
                    removed_ids.append(rel.get("Id"))
                    self.touch(rname)
        return removed_ids

    def remove_content_type_override(self, part: str) -> None:
        root = self.xml("[Content_Types].xml")
        for ov in list(root.findall(q("ct:Override"))):
            if ov.get("PartName", "").lstrip("/") == part:
                root.remove(ov)
                self.touch("[Content_Types].xml")

    def save(self) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name in self.order:
                if name not in self.files:
                    continue
                if name in self.dirty and name in self.trees:
                    data = etree.tostring(self.trees[name], xml_declaration=True, encoding="UTF-8", standalone=True)
                else:
                    data = self.files[name]
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))  # keine Zeitstempel-Metadaten
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data)
        return out.getvalue()

    # ---------------------------------------------------------------- Rohtext (Prüfung)
    def all_xml_strings(self) -> list[str]:
        """Alle Texte und Attributwerte aller XML-Teile (für die Restwertsuche in der Qualitätskontrolle)."""
        out = []
        for name in self.order:
            if name not in self.files or not self.is_xml(name):
                continue
            root = self.xml(name)
            if root is None:
                continue
            buf = []
            for el in root.iter():
                if el.text and el.text.strip():
                    buf.append(el.text)
                for v in el.attrib.values():
                    if v and not v.isdigit() and len(v) > 2:
                        buf.append(v)
            out.append("\n".join(buf))
        return out


def resolve_path(base: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    parts = (base.split("/") if base else []) + target.split("/")
    stack: list[str] = []
    for p in parts:
        if p in ("", "."):
            continue
        if p == "..":
            if stack:
                stack.pop()
        else:
            stack.append(p)
    return "/".join(stack)


# -------------------------------------------------------------------- Gruppenbildung
def build_groups(part: str, root: etree._Element, spec: GroupSpec, id_prefix: str = "") -> list[TextGroup]:
    groups: dict[tuple[int, str], TextGroup] = {}
    order: list[tuple[int, str]] = []
    parents: dict[int, etree._Element] = {}

    def group_elem(el):
        cur = el
        while cur is not None:
            if cur.tag in spec.group_tags:
                return cur
            cur = cur.getparent()
        return el

    def get_group(gel, cls) -> TextGroup:
        key = (id(gel), cls)
        if key not in groups:
            idx = len(order)
            groups[key] = TextGroup(id=f"{id_prefix or part}#{idx}", part=part, cls=cls, text="", pieces=[],
                                    elem=gel, index=idx)
            order.append(key)
            parents[id(gel)] = gel
        return groups[key]

    def append(g: TextGroup, text: str, elem, attr=None, local_start=0):
        if not text:
            return
        s = len(g.text)
        g.text += text
        g.pieces.append(Piece(s, len(g.text), elem, attr, local_start))

    for el in root.iter():
        tag = el.tag
        if not isinstance(tag, str):
            continue
        if spec.skip and spec.skip(el):
            continue
        cls = spec.text_tags.get(tag)
        if cls is None and spec.leaf_text and len(el) == 0 and el.text and el.text.strip():
            cls = "content"
        if cls is not None and el.text:
            g = get_group(group_elem(el), cls)
            splitter = spec.splitters.get(tag)
            if splitter:
                for a, b, virtual in splitter(el.text):
                    if virtual is not None:
                        append(g, virtual, None)
                    else:
                        append(g, el.text[a:b], el, None, a)
            else:
                append(g, el.text, el)
        elif tag in spec.break_tags:
            gel = group_elem(el)
            key = (id(gel), "content")
            if key in groups:
                append(groups[key], spec.break_tags[tag], None)
        for (atag, attr, acls) in spec.attrs:
            if tag == atag:
                val = el.get(attr)
                if val and (spec.attr_condition is None or spec.attr_condition(el, attr)):
                    g = get_group(el, f"attr:{localname(attr)}:{acls}")
                    append(g, val, el, attr)
    return [groups[k] for k in order]


def apply_spans(group: TextGroup, spans: Iterable[tuple[int, int]], style: str,
                attr_replacer: Optional[Callable[[etree._Element, str, str], str]] = None) -> set[tuple[int, str]]:
    """Schwärzt Spannen einer Gruppe im XML. Rückgabe: geänderte (id(elem), attr)."""
    targets: dict[tuple[int, Optional[str]], tuple[etree._Element, Optional[str], list[tuple[int, int]]]] = {}
    for s, e in spans:
        for p in group.pieces:
            if p.elem is None or p.end <= s or p.start >= e:
                continue
            ls = p.local_start + max(s, p.start) - p.start
            le = p.local_start + min(e, p.end) - p.start
            key = (id(p.elem), p.attr)
            targets.setdefault(key, (p.elem, p.attr, []))[2].append((ls, le))
    changed = set()
    for key, (elem, attr, ranges) in targets.items():
        if attr is None:
            old = elem.text or ""
            new = redact_string(old, ranges, style)
            if new != old:
                elem.text = new
                if localname(elem.tag) in ("t", "delText", "instrText") and (new != new.strip() or style == "label"):
                    elem.set(XML_SPACE, "preserve")
                changed.add((id(elem), ""))
        else:
            old = elem.get(attr, "")
            new = attr_replacer(elem, attr, old) if attr_replacer else None
            if new is None:
                new = redact_string(old, ranges, style)
            if new != old:
                elem.set(attr, new)
                changed.add((id(elem), attr))
    return changed
