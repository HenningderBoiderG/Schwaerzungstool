"""Zentrale Datenmodelle: Kategorien, Fundstellen, Positionen, Ergebnisse.

Grundsatz: Originalwerte (``Finding.text``) existieren nur im Arbeitsspeicher.
``repr``/``str`` maskieren sie, damit sie nicht versehentlich in Logs landen.
"""
from __future__ import annotations

import enum
import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional


class Category(str, enum.Enum):
    PHONE = "phone"
    EMAIL = "email"
    BANK = "bank"
    NAME = "name"
    SALUTATION = "salutation"
    ADDRESS = "address"
    BIRTHDATE = "birthdate"
    ID_NUMBER = "id_number"

    @property
    def label(self) -> str:
        return CATEGORY_LABELS[self]


CATEGORY_LABELS = {
    Category.PHONE: "Telefon-/Faxnummern",
    Category.EMAIL: "E-Mail-Adressen",
    Category.BANK: "Bankdaten (IBAN, BIC, Konto, Kreditkarte)",
    Category.NAME: "Klarnamen",
    Category.SALUTATION: "Anreden und Adressierungen",
    Category.ADDRESS: "Anschriften",
    Category.BIRTHDATE: "Geburtsdaten",
    Category.ID_NUMBER: "Sonstige Identifikationsnummern",
}


class Decision(str, enum.Enum):
    AUTO = "auto"          # wird automatisch geschwärzt (Konfidenz >= Schwelle)
    REVIEW = "review"      # unsicher – Benutzerentscheidung erforderlich
    APPROVED = "approved"  # vom Benutzer bestätigt
    REJECTED = "rejected"  # vom Benutzer abgelehnt


class Status(str, enum.Enum):
    VERIFIED = "verified"
    PARTIAL = "partial"
    INCOMPLETE = "incomplete"
    FAILED = "failed"

    @property
    def label(self) -> str:
        return {
            Status.VERIFIED: "Vollständig geprüft und geschwärzt",
            Status.PARTIAL: "Geschwärzt, aber nicht vollständig überprüfbar",
            Status.INCOMPLETE: "Unvollständig geschwärzt",
            Status.FAILED: "Verarbeitung fehlgeschlagen",
        }[self]


@dataclass
class Location:
    """Stabile Positionsangabe einer Fundstelle im Quelldokument."""

    segment_id: str
    start: int
    end: int
    # menschenlesbare Beschreibung, z.B. "Seite 2", "Tabelle Kunden!B4", "word/footer1.xml Absatz 3"
    description: str = ""
    page: Optional[int] = None         # PDF (1-basiert)
    sheet: Optional[str] = None        # Excel
    cell: Optional[str] = None         # Excel
    part: Optional[str] = None         # OOXML-Part, z.B. word/document.xml
    paragraph: Optional[int] = None    # Word-Absatzindex im Part
    area: Optional[str] = None         # body/header/footer/comment/footnote/textbox/...

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class Finding:
    category: Category
    text: str               # Originaltext – NUR intern, nie loggen/berichten
    location: Location
    confidence: float
    source: str             # regex / names / spacy / llm / propagation / manual / label
    rule: str = ""
    decision: Decision = Decision.REVIEW
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    note: str = ""

    def __repr__(self) -> str:  # niemals Klartext
        return (f"Finding(id={self.id}, cat={self.category.value}, conf={self.confidence:.2f}, "
                f"src={self.source}, loc={self.location.segment_id}[{self.location.start}:{self.location.end}], "
                f"text={mask(self.text)})")

    __str__ = __repr__

    @property
    def will_redact(self) -> bool:
        return self.decision in (Decision.AUTO, Decision.APPROVED)

    @property
    def value_hash(self) -> str:
        return value_hash(self.text)


def value_hash(text: str) -> str:
    return hashlib.sha256(normalize_value(text).encode("utf-8")).hexdigest()[:16]


def normalize_value(text: str) -> str:
    return " ".join(text.split()).casefold()


def mask(text: str) -> str:
    """Maskierte Darstellung (nur Länge) – geeignet für Logs/Berichte."""
    return f"<{len(text)} Zeichen>"


@dataclass
class Segment:
    """Zusammenhängender Text eines Dokumentbereichs mit stabiler ID.

    ``context`` enthält Hinweise wie Spaltenüberschrift oder Zeilenbeschriftung
    (z. B. bei Excel "Vorname"), die die Erkennung nutzen kann.
    """

    id: str
    text: str
    location: Location
    context: dict[str, Any] = field(default_factory=dict)
    redactable: bool = True  # False: nur zur Prüfung (z.B. OCR ohne Koordinaten)

    def loc(self, start: int, end: int) -> Location:
        base = dict(self.location.__dict__)
        base.update(start=start, end=end)
        return Location(**base)


@dataclass
class Issue:
    """Hinweis/Problem ohne personenbezogene Inhalte."""

    severity: str   # info / warning / error
    code: str
    message: str
    blocks_verified: bool = False  # verhindert Status VERIFIED

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class QCResult:
    passed: bool
    residual_count: int = 0
    residual_by_category: dict[str, int] = field(default_factory=dict)
    known_value_hits: int = 0
    checks: list[dict[str, Any]] = field(default_factory=list)
    unverifiable_areas: list[str] = field(default_factory=list)


@dataclass
class DocumentResult:
    filename: str
    file_format: str
    status: Status = Status.FAILED
    findings: list[Finding] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    qc: Optional[QCResult] = None
    output_bytes: Optional[bytes] = None
    output_filename: Optional[str] = None
    redacted_count: int = 0
    processed_at: str = ""
    error: Optional[str] = None

    def add_issue(self, severity: str, code: str, message: str, blocks_verified: bool = False) -> None:
        self.issues.append(Issue(severity, code, message, blocks_verified))
