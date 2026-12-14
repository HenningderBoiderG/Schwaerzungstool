"""Gemeinsame Schnittstelle der Dokument-Handler."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..config import Config
from ..models import Finding, Issue, Segment

BLOCK = "█"
LABEL = "[GESCHWÄRZT]"


class DocumentError(Exception):
    """Erwarteter Verarbeitungsfehler mit benutzerverständlicher Meldung (ohne personenbezogene Daten)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ApplyResult:
    data: bytes
    applied_ids: set[str] = field(default_factory=set)
    issues: list[Issue] = field(default_factory=list)
    regions: int = 0          # Anzahl tatsächlich geschwärzter Bereiche (nach Zusammenführung)
    actions: list[dict[str, Any]] = field(default_factory=list)  # strukturelle Maßnahmen (ohne Inhalte)


@dataclass
class StructuralCheck:
    """leak=True: Fehlschlag bedeutet, dass Inhalte verblieben sind (-> "Unvollständig geschwärzt").
    leak=False: Fehlschlag bedeutet eingeschränkte Prüfbarkeit (-> "nicht vollständig überprüfbar")."""
    name: str
    passed: bool
    detail: str = ""
    leak: bool = False


def redact_string(value: str, ranges: list[tuple[int, int]], style: str) -> str:
    """Ersetzt Bereiche eines Strings. 'block': gleiche Länge (Leerraum bleibt), 'label': Kennzeichnung."""
    if not ranges:
        return value
    merged: list[list[int]] = []
    for s, e in sorted(ranges):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    out, pos = [], 0
    for s, e in merged:
        out.append(value[pos:s])
        chunk = value[s:e]
        if style == "label":
            out.append(LABEL if chunk.strip() else chunk)
        else:
            out.append("".join(ch if ch.isspace() else BLOCK for ch in chunk))
        pos = e
    out.append(value[pos:])
    return "".join(out)


class DocumentHandler(ABC):
    format_name = ""
    extensions: tuple[str, ...] = ()

    def __init__(self, data: bytes, config: Config):
        self.data = data
        self.cfg = config
        self.issues: list[Issue] = []
        # In der Qualitätskontrolle wird die OCR-Qualität geschwärzter Bilder nicht bewertet
        # (schwarze Balken erzeugen erwartungsgemäß unsichere OCR-Wörter); maßgeblich ist die Originalanalyse.
        self.qc_mode = False

    def issue(self, severity: str, code: str, message: str, blocks: bool = False) -> None:
        self.issues.append(Issue(severity, code, message, blocks))

    @abstractmethod
    def segments(self) -> list[Segment]:
        """Alle Textbereiche (inkl. versteckter Bereiche) mit stabilen IDs."""

    @abstractmethod
    def apply(self, findings: list[Finding]) -> ApplyResult:
        """Schwärzt alle Fundstellen mit will_redact=True und liefert die neue Datei."""

    @abstractmethod
    def structural_checks(self) -> list[StructuralCheck]:
        """Strukturprüfung des (geschwärzten) Dokuments, das dieser Handler geladen hat."""

    def raw_texts(self) -> list[str]:
        """Zusätzliche Rohtexte für die Restwertsuche (z. B. alle XML-Texte und Attribute)."""
        return []

    def postprocess_findings(self, findings: list[Finding]) -> list[Finding]:
        return findings
