"""Ablaufsteuerung: Import -> Extraktion -> Erkennung -> (Kontrolle) -> Schwärzung -> Qualitätskontrolle -> Status."""
from __future__ import annotations

import copy
import logging
import re
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Optional

from .config import Config
from .detection.engine import DetectionEngine
from .documents.base import BLOCK, DocumentError, DocumentHandler
from .documents.docx import DocxHandler
from .documents.pdf import PdfHandler
from .documents.xlsx import XlsxHandler
from .models import (Category, Decision, DocumentResult, Finding, Issue, Location, QCResult, Segment, Status,
                     normalize_value)

log = logging.getLogger(__name__)


def _log_unexpected(what: str, exc: BaseException) -> None:
    """Protokolliert nur Ausnahmetyp und Code-Stellen – nie die Meldung (sie kann Dokumentinhalt enthalten)."""
    frames = "".join(traceback.format_tb(exc.__traceback__))
    log.error("%s fehlgeschlagen (%s)\n%s", what, type(exc).__name__, frames)

HANDLERS: dict[str, type[DocumentHandler]] = {}
for _cls in (PdfHandler, DocxHandler, XlsxHandler):
    for _ext in _cls.extensions:
        HANDLERS[_ext] = _cls
SUPPORTED = tuple(sorted(HANDLERS))


@dataclass
class Analysis:
    filename: str
    file_format: str
    data: bytes
    config: Config
    handler: Optional[DocumentHandler] = None
    segments: list[Segment] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    safe_filename: str = ""
    error: Optional[str] = None
    error_code: Optional[str] = None
    llm_stats: dict = field(default_factory=dict)
    handler_used: bool = False

    @property
    def review_needed(self) -> list[Finding]:
        return [f for f in self.findings if f.decision == Decision.REVIEW]

    def segment_text(self, segment_id: str) -> str:
        for s in self.segments:
            if s.id == segment_id:
                return s.text
        return ""


def _handler_cls(filename: str, data: bytes) -> type[DocumentHandler]:
    ext = PurePath(filename).suffix.lower()
    cls = HANDLERS.get(ext)
    if cls is None:
        raise DocumentError("unsupported", f"Nicht unterstütztes Dateiformat '{ext or '?'}'. Unterstützt: PDF, DOCX, XLSX.")
    if cls is PdfHandler and not data.lstrip()[:5].startswith(b"%PDF"):
        raise DocumentError("format_mismatch", "Die Datei ist kein gültiges PDF (Dateiendung passt nicht zum Inhalt).")
    if cls is not PdfHandler and not data.startswith(b"PK") and not data.startswith(b"\xd0\xcf\x11\xe0"):
        raise DocumentError("format_mismatch", "Die Datei ist kein gültiges Office-Dokument (Dateiendung passt nicht zum Inhalt).")
    return cls


def analyze(data: bytes, filename: str, config: Config, llm_client=None) -> Analysis:
    """Erkennung ohne Veränderung. Die Originaldaten bleiben unverändert im Speicher."""
    ext = PurePath(filename).suffix.lower()
    an = Analysis(filename=filename, file_format=ext.lstrip(".").upper(), data=data, config=config)
    try:
        cls = _handler_cls(filename, data)
        an.handler = cls(data, config)
        an.segments = an.handler.segments()
        engine = DetectionEngine(config, llm_client)
        findings = engine.detect(an.segments)
        an.findings = an.handler.postprocess_findings(findings)
        an.llm_stats = engine.llm_stats
        an.issues.extend(engine.issues)
        an.issues.extend(an.handler.issues)
        seg_by_id = {s.id: s for s in an.segments}
        no_pos = [f for f in an.findings if not seg_by_id.get(f.location.segment_id, Segment("", "", f.location)).redactable]
        for f in no_pos:
            if f.decision == Decision.AUTO:
                f.decision = Decision.REVIEW
            f.note = "Keine schwärzbare Position (z. B. eingebettete Datei) – manuelle Prüfung"
        if no_pos:
            an.issues.append(Issue("warning", "no_position",
                                   f"{len(no_pos)} Fundstellen ohne schwärzbare Positionszuordnung – werden nicht automatisch geschwärzt.",
                                   True))
        an.safe_filename = _safe_filename(filename, config)
    except DocumentError as exc:
        an.error, an.error_code = exc.message, exc.code
    except Exception as exc:  # unerwartet: keine Inhalte in Meldung
        _log_unexpected("Analyse", exc)
        an.error, an.error_code = f"Unerwarteter Fehler bei der Analyse ({type(exc).__name__}).", "internal"
    return an


def _safe_filename(filename: str, config: Config) -> str:
    """Dateiname ohne personenbezogene Angaben (für Ausgabedatei und Bericht)."""
    p = PurePath(filename)
    stem = p.stem
    probe = re.sub(r"[_]+", " ", stem)
    seg = Segment("filename", probe, Location("filename", 0, 0, description="Dateiname"))
    cfg = copy.deepcopy(config)
    cfg.llm.enabled = False
    cfg.thresholds.auto = min(cfg.thresholds.auto, 0.7)
    findings = DetectionEngine(cfg).detect([seg], use_llm=False)
    chars = list(stem)
    for f in findings:
        if f.confidence >= 0.6:
            for i in range(f.location.start, f.location.end):
                if chars[i] not in " _-.":
                    chars[i] = "X"
    stem = "".join(chars)
    stem = re.sub(r"X{2,}", "XXX", stem)
    return f"{stem}{p.suffix}"


def set_decisions(an: Analysis, decisions: dict[str, Decision]) -> None:
    for f in an.findings:
        if f.id in decisions:
            f.decision = decisions[f.id]


def add_manual(an: Analysis, term: str, category: Category = Category.NAME) -> int:
    """Manuelle Ergänzung: alle Vorkommen eines Begriffs im Dokument hinzufügen (Konfidenz 1.0)."""
    from .detection.ml import anchor_all
    n = 0
    term = term.strip()
    if not term:
        return 0
    for seg in an.segments:
        for s, e in anchor_all(seg.text, term):
            if any(f.location.segment_id == seg.id and f.location.start <= s and e <= f.location.end and f.will_redact
                   for f in an.findings):
                continue
            an.findings.append(Finding(category=category, text=seg.text[s:e], location=seg.loc(s, e), confidence=1.0,
                                       source="manual", rule="manual_term", decision=Decision.APPROVED))
            n += 1
    return n


# --------------------------------------------------------------------------- Schwärzen + Prüfen
def redact(an: Analysis) -> DocumentResult:
    res = DocumentResult(filename=an.safe_filename or an.filename, file_format=an.file_format,
                         findings=an.findings, issues=list(an.issues),
                         processed_at=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"))
    if an.error:
        res.status, res.error = Status.FAILED, an.error
        return res
    try:
        handler = an.handler
        if handler is None or an.handler_used:
            handler = type(an.handler)(an.data, an.config)
            handler.segments()
        an.handler_used = True
        applied = handler.apply(an.findings)
        res.issues.extend(i for i in handler.issues if i not in res.issues)
        res.output_bytes = applied.data
        res.redacted_count = applied.regions
        to_redact = [f for f in an.findings if f.will_redact]
        missing = [f for f in to_redact if f.id not in applied.applied_ids]
        if missing:
            res.add_issue("error", "not_applied",
                          f"{len(missing)} freigegebene Fundstellen konnten nicht geschwärzt werden.", True)
        res.qc = verify(an, applied.data, handler)
        res.qc.checks.extend({"name": a.get("action"), "type": "action", "count": a.get("count")} for a in applied.actions)
        res.status = _status(an, res, missing)
        stem = PurePath(res.filename).stem
        res.output_filename = f"{stem}_geschwaerzt{PurePath(an.filename).suffix.lower()}"
    except DocumentError as exc:
        res.status, res.error = Status.FAILED, exc.message
        res.output_bytes = None
    except Exception as exc:
        _log_unexpected("Schwärzung", exc)
        res.status, res.error = Status.FAILED, f"Unerwarteter Fehler bei der Schwärzung ({type(exc).__name__})."
        res.output_bytes = None
    return res


def _status(an: Analysis, res: DocumentResult, missing: list[Finding]) -> Status:
    qc = res.qc
    if qc is None:
        return Status.FAILED
    leak_failed = any(c.get("leak") and not c.get("passed") for c in qc.checks if c.get("type") == "structural")
    if qc.residual_count or qc.known_value_hits or leak_failed or missing:
        return Status.INCOMPLETE
    coverage_failed = any((not c.get("leak")) and not c.get("passed") for c in qc.checks if c.get("type") == "structural")
    open_review = any(f.decision == Decision.REVIEW for f in an.findings)
    blocking = any(i.blocks_verified for i in res.issues)
    if coverage_failed or open_review or blocking or qc.unverifiable_areas:
        return Status.PARTIAL
    return Status.VERIFIED


def verify(an: Analysis, output: bytes, applied_handler: Optional[DocumentHandler] = None) -> QCResult:
    """Unabhängige Qualitätskontrolle: Ergebnisdatei neu einlesen, erneut erkennen, Restwerte suchen,
    Struktur prüfen. Ergebnis ist nur dann 'bestanden', wenn alle Prüfungen bestanden sind."""
    cfg = copy.deepcopy(an.config)
    cfg.llm.enabled = False          # Prüfung lokal und reproduzierbar
    cfg.redact_uncertain = False
    qc = QCResult(passed=False)
    try:
        out = type(an.handler)(output, cfg)
        out.qc_mode = True
        segs = out.segments()
    except Exception as exc:
        qc.checks.append({"type": "structural", "name": "Ergebnisdatei lesbar", "passed": False, "leak": True,
                          "detail": type(exc).__name__})
        return qc
    qc.checks.append({"type": "structural", "name": "Ergebnisdatei lesbar", "passed": True, "leak": True, "detail": ""})

    kept_values = {normalize_value(f.text) for f in an.findings if not f.will_redact}
    redacted_values = {normalize_value(f.text) for f in an.findings if f.will_redact} - kept_values

    # 1) erneute Erkennung mit allen Mustern
    engine = DetectionEngine(cfg)
    found = engine.detect(segs, use_llm=False)
    residual = []
    for f in found:
        if f.confidence < cfg.thresholds.auto:
            continue
        val = normalize_value(f.text)
        if val in kept_values or not val.strip(BLOCK + " "):
            continue
        remainder = re.sub(r"[^\w]", "", f.text.replace(BLOCK, ""))
        if BLOCK in f.text and (len(remainder) < 3 or "column_label" in f.rule):
            continue
        residual.append(f)
    qc.residual_count = len(residual)
    for f in residual:
        qc.residual_by_category[f.category.value] = qc.residual_by_category.get(f.category.value, 0) + 1

    # 2) Restwertsuche: ursprüngliche Fundstellen dürfen nirgends mehr vorkommen (auch nicht in Rohdaten)
    haystacks = [s.text for s in segs] + out.raw_texts()
    hits = 0
    compact_hay = None
    for val in redacted_values:
        if len(val) < 3:
            continue
        rx = re.compile(r"(?<![\w])" + r"\s+".join(re.escape(p) for p in val.split()) + r"(?![\w])", re.IGNORECASE)
        n = sum(len(rx.findall(h)) for h in haystacks)
        compact = re.sub(r"[^0-9a-z]", "", val)
        if n == 0 and len(compact) >= 8 and sum(ch.isdigit() for ch in compact) >= 6:
            if compact_hay is None:
                compact_hay = [re.sub(r"[^0-9a-z]", "", h.casefold()) for h in haystacks]
            n = sum(h.count(compact) for h in compact_hay)
        hits += n
    qc.known_value_hits = hits

    # 3) Strukturprüfungen (Metadaten, Änderungsverfolgung, Anhänge, Redaktionsannotationen …)
    for c in out.structural_checks():
        qc.checks.append({"type": "structural", "name": c.name, "passed": c.passed, "leak": c.leak, "detail": c.detail})
    qc.unverifiable_areas = sorted(set(getattr(out, "unverifiable", [])) | set(getattr(an.handler, "unverifiable", [])))
    qc.checks.append({"type": "content", "name": "Erneute Mustererkennung im Ergebnis", "passed": qc.residual_count == 0,
                      "leak": True, "detail": f"{qc.residual_count} verbleibende Treffer"})
    qc.checks.append({"type": "content", "name": "Restwertsuche (Text, XML, Attribute, Inhaltsströme)",
                      "passed": hits == 0, "leak": True, "detail": f"{hits} Vorkommen ursprünglicher Werte"})
    qc.passed = (qc.residual_count == 0 and hits == 0
                 and all(c["passed"] for c in qc.checks if c.get("type") == "structural" and c.get("leak")))
    return qc


def process(data: bytes, filename: str, config: Config, llm_client=None) -> tuple[Analysis, DocumentResult]:
    """Vollautomatischer Ablauf (CLI): Analyse + Schwärzung + Prüfung."""
    an = analyze(data, filename, config, llm_client)
    return an, redact(an)
