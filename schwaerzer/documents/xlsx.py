"""Excel (XLSX): alle (auch ausgeblendete) Blätter, Zellen, gemeinsame Zeichenfolgen, Inline-Text,
Zahlenzellen, Formeln, Blattnamen, definierte Namen, Kommentare (klassisch + Threads), Kopf-/Fußzeilen,
Zeichnungen/Textfelder, Diagramm- und Pivot-Caches, externe Verknüpfungen, Metadaten, Bilder (OCR)."""
from __future__ import annotations

import re
from collections import defaultdict

from lxml import etree

from ..detection.patterns import label_category
from ..models import Location
from .base import ApplyResult, DocumentError, StructuralCheck
from .office import OfficeHandler, split_cell_ref
from .ooxml import NS, GroupSpec, TextGroup, localname, q

X = NS["x"]
HF_TAGS = [q(f"x:{t}") for t in ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter")]
HF_CODE_RE = re.compile(r'&(?:"[^"]*"|\d+|[LCRPNDTZFAGKBISUEXYH&])')


def _hf_splitter(text: str):
    """Kopf-/Fußzeilen-Formatcodes (&L, &P, &"Arial,Fett" …) als Trenner behandeln."""
    out, pos = [], 0
    for m in HF_CODE_RE.finditer(text):
        if m.start() > pos:
            out.append((pos, m.start(), None))
        out.append((m.start(), m.end(), "\n"))
        pos = m.end()
    if pos < len(text):
        out.append((pos, len(text), None))
    return out


def _skip_index_values(el) -> bool:
    if el.tag == q("x:v"):
        parent = el.getparent()
        if parent is not None and parent.tag == q("x:c") and parent.get("t") in ("s", "b", "e"):
            return True
    return False


SHEET_SPEC = GroupSpec(
    group_tags={q("x:c")},
    text_tags={q("x:t"): "content", q("x:v"): "content", q("x:f"): "formula", **{t: "content" for t in HF_TAGS}},
    skip=_skip_index_values,
    splitters={t: _hf_splitter for t in HF_TAGS},
)
SST_SPEC = GroupSpec(group_tags={q("x:si")}, text_tags={q("x:t"): "content"})
COMMENTS_SPEC = GroupSpec(group_tags={q("x:comment")}, text_tags={q("x:t"): "content", q("x:author"): "author"})
THREADED_SPEC = GroupSpec(group_tags={q("tc:threadedComment")}, text_tags={q("tc:text"): "content"})
WORKBOOK_SPEC = GroupSpec(text_tags={q("x:definedName"): "formula"}, attrs=[(q("x:sheet"), "name", "sheetname")])
DRAWING_SPEC = GroupSpec(group_tags={q("a:p")}, text_tags={q("a:t"): "content"},
                         attrs=[(q("xdr:cNvPr"), "descr", "alt"), (q("xdr:cNvPr"), "title", "alt")])
CHART_SPEC = GroupSpec(group_tags={q("a:p"), q("c:pt")}, text_tags={q("a:t"): "content", q("c:v"): "content"})
PIVOT_SPEC = GroupSpec(attrs=[(q("x:s"), "v", "value"), (q("x:cacheField"), "name", "field")])
TABLE_SPEC = GroupSpec(attrs=[(q("x:tableColumn"), "name", "column")])
EXTLINK_SPEC = GroupSpec(group_tags={q("x:cell")}, text_tags={q("x:v"): "content"},
                         attrs=[(q("x:sheetName"), "val", "sheetname")])

FORMULA_ELEMS = {"f", "definedName", "formula", "formula1", "formula2"}


class XlsxHandler(OfficeHandler):
    format_name = "XLSX"
    extensions = (".xlsx", ".xlsm", ".xltx")
    media_prefix = "xl"

    def __init__(self, data, config):
        super().__init__(data, config)
        if "xl/workbook.xml" not in self.pkg.files:
            raise DocumentError("corrupt", "Keine Excel-Arbeitsmappe (xl/workbook.xml fehlt).")
        self._read_workbook()

    # --------------------------------------------------------------- Struktur
    def _read_workbook(self) -> None:
        wb = self.pkg.xml("xl/workbook.xml")
        rels = self.pkg.relationships("xl/workbook.xml")
        self.sheets: list[dict] = []
        sheets_el = wb.find(q("x:sheets"))
        for i, sh in enumerate(sheets_el if sheets_el is not None else []):
            rid = sh.get(q("r:id"))
            part = rels.get(rid, ("", "", ""))[1]
            self.sheets.append({"index": i + 1, "name": sh.get("name", ""), "state": sh.get("state", "visible"),
                                "part": part, "elem": sh})
        self.sheet_by_part = {s["part"]: s for s in self.sheets}
        self.sst_part = next((t for (ty, t, _) in rels.values() if ty.endswith("/sharedStrings")), None)
        hidden = [s for s in self.sheets if s["state"] != "visible"]
        if hidden:
            self.issue("info", "hidden_sheets", f"{len(hidden)} ausgeblendete Tabellenblätter werden mitverarbeitet.")
        self._build_cell_index()

    def _sst_texts(self) -> list[str]:
        if not self.sst_part:
            return []
        root = self.pkg.xml(self.sst_part)
        if root is None:
            return []
        return ["".join(t.text or "" for t in si.iter(q("x:t")) if t.getparent().tag != q("x:rPh"))
                for si in root.findall(q("x:si"))]

    def _build_cell_index(self) -> None:
        sst = self._sst_texts()
        self.si_cells: dict[int, list[tuple[dict, str]]] = defaultdict(list)
        self.cell_labels: dict[tuple[str, str], list[str]] = {}
        hidden_rows = hidden_cols = 0
        for sh in self.sheets:
            root = self.pkg.xml(sh["part"])
            if root is None:
                continue
            grid: dict[int, dict[str, str]] = defaultdict(dict)
            for row in root.iter(q("x:row")):
                if row.get("hidden") in ("1", "true"):
                    hidden_rows += 1
            for col in root.iter(q("x:col")):
                if col.get("hidden") in ("1", "true"):
                    hidden_cols += 1
            for c in root.iter(q("x:c")):
                ref = c.get("r", "")
                col, rown = split_cell_ref(ref)
                t = c.get("t")
                text = ""
                v = c.find(q("x:v"))
                if t == "s" and v is not None and (v.text or "").strip().isdigit():
                    idx = int(v.text)
                    self.si_cells[idx].append((sh, ref))
                    text = sst[idx] if idx < len(sst) else ""
                elif t == "inlineStr":
                    text = "".join(x.text or "" for x in c.iter(q("x:t")))
                elif v is not None:
                    text = v.text or ""
                if col:
                    grid[rown][col] = text.strip()
            # Kopfzeile: erste Zeile (unter den ersten 5) mit überwiegend kurzen Texten
            header_row = None
            for rown in sorted(grid)[:5]:
                vals = [x for x in grid[rown].values() if x]
                if vals and sum(1 for x in vals if not re.fullmatch(r"[\d.,\s-]+", x) and len(x) <= 40) >= max(1, 0.6 * len(vals)) \
                        and any(label_category(x) for x in vals):
                    header_row = rown
                    break
            for rown, cols in grid.items():
                ordered = sorted(cols, key=lambda c: (len(c), c))
                for col in cols:
                    labels = []
                    if rown == header_row or label_category(cols[col]):
                        continue  # Beschriftungen selbst sind keine Werte
                    if header_row is not None and rown > header_row and grid[header_row].get(col):
                        labels.append(grid[header_row][col])
                    i = ordered.index(col)
                    if i > 0:
                        left = cols.get(ordered[i - 1], "")
                        if left and len(left) <= 40:
                            labels.append(left)
                    if labels:
                        self.cell_labels[(sh["part"], f"{col}{rown}")] = labels
        if hidden_rows or hidden_cols:
            self.issue("info", "hidden_rows_cols",
                       f"{hidden_rows} ausgeblendete Zeilen und {hidden_cols} ausgeblendete Spaltenbereiche werden mitverarbeitet.")

    def comment_parts(self) -> list[str]:
        return self.pkg.names(r"xl/(?:comments\d*|comments/comment\d+)\.xml")

    def part_specs(self):
        specs = []
        if self.sst_part:
            specs.append((self.sst_part, SST_SPEC, "Zellen (gemeinsame Zeichenfolgen)"))
        for sh in self.sheets:
            specs.append((sh["part"], SHEET_SPEC, "Zellen"))
        specs.append(("xl/workbook.xml", WORKBOOK_SPEC, "Arbeitsmappe (Blattnamen/Namen)"))
        for name in self.comment_parts():
            specs.append((name, COMMENTS_SPEC, "Kommentare/Notizen"))
        for name in self.pkg.names(r"xl/threadedComments/.*\.xml"):
            specs.append((name, THREADED_SPEC, "Kommentar-Threads"))
        for name in self.pkg.names(r"xl/drawings/drawing\d+\.xml"):
            specs.append((name, DRAWING_SPEC, "Zeichnungen/Textfelder"))
        for name in self.pkg.names(r"xl/charts/chart\d+\.xml"):
            specs.append((name, CHART_SPEC, "Diagramme (Cache)"))
        for name in self.pkg.names(r"xl/pivotCache/pivotCache(Definition|Records)\d+\.xml"):
            specs.append((name, PIVOT_SPEC, "Pivot-Cache"))
        for name in self.pkg.names(r"xl/tables/table\d+\.xml"):
            specs.append((name, TABLE_SPEC, "Tabellen (Spaltennamen)"))
        for name in self.pkg.names(r"xl/externalLinks/externalLink\d+\.xml"):
            specs.append((name, EXTLINK_SPEC, "Externe Verknüpfungen (Cache)"))
        return specs

    def describe(self, g: TextGroup, area: str):
        ctx: dict = {}
        sheet = cell = None
        desc = area
        if g.part == self.sst_part:
            idx = g.index_in_part if hasattr(g, "index_in_part") else self._si_index(g)
            cells = self.si_cells.get(idx, [])
            labels = []
            for sh, ref in cells:
                labels.extend(self.cell_labels.get((sh["part"], ref), []))
            if labels:
                ctx["labels"] = list(dict.fromkeys(labels))
            if cells:
                sh, ref = cells[0]
                sheet, cell = sh["name"], ref
                more = f" (+{len(cells) - 1} weitere Zellen)" if len(cells) > 1 else ""
                desc = f"Tabellenblatt {sh['index']}, Zelle {ref}{more}"
            else:
                desc = "Gemeinsame Zeichenfolge (keiner Zelle zugeordnet)"
        elif g.part in self.sheet_by_part:
            sh = self.sheet_by_part[g.part]
            sheet = sh["name"]
            hidden = " [ausgeblendetes Blatt]" if sh["state"] != "visible" else ""
            if g.elem.tag == q("x:c"):
                cell = g.elem.get("r", "")
                labels = self.cell_labels.get((g.part, cell), [])
                if labels and g.cls == "content":
                    ctx["labels"] = labels
                kind = "Formel" if g.cls == "formula" else "Zelle"
                desc = f"Tabellenblatt {sh['index']}{hidden}, {kind} {cell}"
            else:
                desc = f"Tabellenblatt {sh['index']}{hidden}, Kopf-/Fußzeile"
                area = "Kopf-/Fußzeile"
        elif g.cls.startswith("attr:name:sheetname"):
            sh = next((s for s in self.sheets if s["elem"] is g.elem), None)
            desc = f"Blattname (Tabellenblatt {sh['index'] if sh else '?'})"
        else:
            desc = f"{area} ({g.part.rsplit('/', 1)[-1]}, Bereich {g.index + 1})"
        loc = Location(segment_id=g.id, start=0, end=0, description=desc, part=g.part, sheet=sheet, cell=cell,
                       area=area)
        return loc, ctx

    def _si_index(self, g: TextGroup) -> int:
        root = self.pkg.xml(self.sst_part)
        if not hasattr(self, "_si_pos"):
            self._si_pos = {id(si): i for i, si in enumerate(root.findall(q("x:si")))}
        return self._si_pos.get(id(g.elem), -1)

    # --------------------------------------------------------------- Schwärzen
    def pre_apply(self, by_seg, result: ApplyResult) -> None:
        # 1) Blattnamen umbenennen (eindeutig, Formelbezüge mitziehen)
        renames: dict[str, str] = {}
        used = {s["name"] for s in self.sheets}
        for sid in list(by_seg):
            g = self.groups.get(sid)
            if g is None or not g.cls.startswith("attr:name:sheetname") or g.part != "xl/workbook.xml":
                continue
            sh = next((s for s in self.sheets if s["elem"] is g.elem), None)
            if sh is None:
                continue
            new = f"Blatt{sh['index']}"
            k = 1
            while new in used:
                new = f"Blatt{sh['index']}_{k}"
                k += 1
            used.add(new)
            renames[sh["name"]] = new
            g.elem.set("name", new)
            self.pkg.touch("xl/workbook.xml")
            result.applied_ids.update(f.id for f in by_seg.pop(sid))
            result.regions += 1
        if renames:
            self._rewrite_sheet_refs(renames)
            result.actions.append({"action": "sheets_renamed", "count": len(renames)})
            self.issue("info", "sheets_renamed",
                       f"{len(renames)} Tabellenblätter mit personenbezogenem Namen wurden neutral umbenannt.")
        # 2) Formeln mit Fundstellen
        removed = 0
        for sid in list(by_seg):
            g = self.groups.get(sid)
            if g is None or g.cls != "formula":
                continue
            fs = by_seg.pop(sid)
            current = "".join((p.elem.text or "") for p in g.pieces if p.elem is not None)
            still = any(f.text.strip() and f.text.strip().casefold() in current.casefold() for f in fs)
            if not still:
                result.applied_ids.update(f.id for f in fs)  # durch Umbenennung erledigt
                continue
            if g.elem.tag == q("x:definedName"):
                g.elem.text = "#REF!"
                self.pkg.touch(g.part)
            else:
                removed += self._remove_formula(g)
            result.applied_ids.update(f.id for f in fs)
            result.regions += len(fs)
        if removed:
            result.actions.append({"action": "formulas_replaced_by_values", "count": removed})
            self.issue("warning", "formula_conflict",
                       f"{removed} Formeln enthielten personenbezogene Angaben und wurden durch ihren "
                       "(geschwärzten) Wert ersetzt; die Berechnung dieser Zellen entfällt.")
            self._drop_calc_chain()

    def _rewrite_sheet_refs(self, renames: dict[str, str]) -> None:
        def fmt(name: str) -> str:
            return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", name) else "'" + name.replace("'", "''") + "'"
        pats = []
        for old, new in renames.items():
            quoted = re.escape("'" + old.replace("'", "''") + "'")
            pats.append((re.compile(rf"{quoted}!"), fmt(new) + "!"))
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", old):
                pats.append((re.compile(rf"(?<![A-Za-z0-9_.'\]]){re.escape(old)}!"), fmt(new) + "!"))
        for name in self.pkg.names(r"xl/.*\.xml"):
            root = self.pkg.xml(name)
            touched = False
            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                if localname(el.tag) in FORMULA_ELEMS and el.text:
                    new = el.text
                    for rx, rep in pats:
                        new = rx.sub(rep, new)
                    if new != el.text:
                        el.text = new
                        touched = True
                if localname(el.tag) == "worksheetSource" and el.get("sheet") in renames:
                    el.set("sheet", renames[el.get("sheet")])
                    touched = True
            if touched:
                self.pkg.touch(name)
        app = self.pkg.xml("docProps/app.xml")
        if app is not None:
            for el in app.iter(f"{{{NS['vt']}}}lpstr"):
                if el.text in renames:
                    el.text = renames[el.text]
                    self.pkg.touch("docProps/app.xml")

    def _remove_formula(self, g: TextGroup) -> int:
        f = g.pieces[0].elem if g.pieces else None
        if f is None or f.getparent() is None:
            return 0
        cell = f.getparent()
        sheet_root = cell
        while sheet_root.getparent() is not None:
            sheet_root = sheet_root.getparent()
        n = 0
        if f.get("t") == "shared" and f.get("si") is not None:
            si = f.get("si")
            for other in list(sheet_root.iter(q("x:f"))):
                if other.get("t") == "shared" and other.get("si") == si and other.getparent() is not None:
                    other.getparent().remove(other)
                    n += 1
        else:
            cell.remove(f)
            n = 1
        self.pkg.touch(g.part)
        return n

    def _drop_calc_chain(self) -> None:
        for name in self.pkg.names(r"xl/calcChain\.xml"):
            self.pkg.remove(name)
            self.pkg.remove_content_type_override(name)
            self.pkg.remove_relationship_targets(lambda t, n=name: t == n)

    def on_group_changed(self, g: TextGroup, changed, fs, result: ApplyResult) -> None:
        """Zahlenzellen, deren Wert geschwärzt wurde, in Textzellen umwandeln (gültiges XLSX)."""
        if g.elem.tag != q("x:c"):
            return
        c = g.elem
        v = c.find(q("x:v"))
        if v is None or (id(v), "") not in changed:
            return
        t = c.get("t")
        if t in (None, "n", "d"):
            text = v.text or ""
            c.remove(v)
            if c.find(q("x:f")) is not None:  # Formel liefert Zahl -> Formel entfernen, Wert statisch
                c.remove(c.find(q("x:f")))
                self._drop_calc_chain()
            is_el = etree.SubElement(c, q("x:is"))
            t_el = etree.SubElement(is_el, q("x:t"))
            t_el.text = text
            c.set("t", "inlineStr")

    def post_apply(self, by_seg, result: ApplyResult) -> None:
        if self.cfg.privacy.scrub_metadata:
            for name in self.comment_parts():
                root = self.pkg.xml(name)
                for a in root.iter(q("x:author")):
                    a.text = "Autor"
                self.pkg.touch(name)
        if self.cfg.privacy.remove_comments:
            n = 0
            for name in self.comment_parts() + self.pkg.names(r"xl/threadedComments/.*\.xml"):
                root = self.pkg.xml(name)
                for cl in root.iter(q("x:commentList"), q("tc:threadedComment")):
                    pass
                for el in list(root.iter(q("x:comment"))):
                    t = el.find(q("x:text"))
                    if t is not None:
                        for child in list(t):
                            t.remove(child)
                        r = etree.SubElement(t, q("x:t"))
                        r.text = ""
                        n += 1
                for el in list(root.iter(q("tc:text"))):
                    el.text = ""
                    n += 1
                self.pkg.touch(name)
            result.actions.append({"action": "comments_emptied", "count": n})

    def structural_checks(self) -> list[StructuralCheck]:
        checks = super().structural_checks()
        ext = self.pkg.names(r"xl/externalLinks/.*")
        if ext:
            checks.append(StructuralCheck("Externe Verknüpfungen geprüft", True,
                                          f"{len(ext)} externe Verknüpfungen (Cache-Werte geprüft)"))
        return checks
