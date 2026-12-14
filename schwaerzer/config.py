"""Konfiguration (Kategorien, Schwellenwerte, Datenschutz, OCR, KI)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from .models import Category


@dataclass
class Thresholds:
    auto: float = 0.80        # >= auto: automatisch schwärzen
    minimum: float = 0.40     # <  minimum: verwerfen
    very_high: float = 0.95   # nur Anzeige/Bericht


@dataclass
class OCRConfig:
    # "auto": Seiten ohne/kaum Text und Bilder in Word/Excel werden per OCR geprüft
    # "always": zusätzlich jede PDF-Seite komplett per OCR prüfen (langsam, gründlich)
    # "off": kein OCR – bildbasierte Inhalte gelten als nicht prüfbar
    mode: str = "auto"
    language: str = "deu+eng"
    dpi: int = 300
    min_text_chars: int = 25       # weniger Textzeichen -> Seite gilt als Scan
    min_word_confidence: int = 30  # Tesseract-Wortkonfidenz


@dataclass
class LLMConfig:
    enabled: bool = False
    provider: str = "anthropic"          # anthropic
    model: str = "claude-opus-5-5"
    max_chars_per_request: int = 12000
    # strukturierte Daten (E-Mail, IBAN, Telefon …) vor Übertragung maskieren
    mask_structured_before_sending: bool = True
    timeout_s: float = 120.0


@dataclass
class PrivacyConfig:
    # Kommentare/Notizen in Office-Dateien vollständig entfernen statt schwärzen
    remove_comments: bool = False
    # Änderungsverfolgung: gelöschten Text entfernen, Einfügungen übernehmen
    accept_tracked_changes: bool = True
    # personenbezogene Metadaten (Autor, zuletzt geändert von, Firma …) leeren
    scrub_metadata: bool = True
    # eingebettete Dateien/Objekte (OLE, PDF-Anhänge) entfernen
    remove_embedded_files: bool = True
    # eingebettete Bilder in Word/Excel durch neutrale Platzhalter ersetzen
    replace_embedded_images: bool = False
    # Schwärzungszeichen: "block" (gleiche Länge, Layout bleibt) oder "label" ([GESCHWÄRZT])
    replacement_style: str = "block"
    # Grußformel ("Sehr geehrter") in Anrede-Schwärzung einbeziehen
    salutation_include_greeting: bool = True


@dataclass
class Config:
    categories: dict[str, bool] = field(default_factory=lambda: {c.value: True for c in Category})
    thresholds: Thresholds = field(default_factory=Thresholds)
    ocr: OCRConfig = field(default_factory=OCRConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    use_spacy: bool = True            # wenn installiert
    spacy_model: str = "de_core_news_lg"
    # bekannte Namen projektweit nachziehen (alle Vorkommen eines erkannten Namens)
    propagate_known_values: bool = True
    # Unsichere Treffer ohne Benutzerentscheidung trotzdem schwärzen (CLI-Option)
    redact_uncertain: bool = False
    # zusätzliche Begriffe, die immer geschwärzt werden (z. B. Projektnamen)
    custom_terms: list[str] = field(default_factory=list)
    # Begriffe, die nie geschwärzt werden (z. B. eigener Firmenname)
    allow_list: list[str] = field(default_factory=list)

    def enabled(self, cat: Category) -> bool:
        return bool(self.categories.get(cat.value, False))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        cfg = cls()
        for key, value in data.items():
            if key == "thresholds":
                cfg.thresholds = Thresholds(**value)
            elif key == "ocr":
                cfg.ocr = OCRConfig(**value)
            elif key == "llm":
                cfg.llm = LLMConfig(**value)
            elif key == "privacy":
                cfg.privacy = PrivacyConfig(**value)
            elif key == "categories":
                cfg.categories.update(value)
            elif hasattr(cfg, key):
                setattr(cfg, key, value)
        return cfg

    @classmethod
    def load(cls, path: Optional[str | Path] = None) -> "Config":
        path = path or os.environ.get("SCHWAERZER_CONFIG")
        if path and Path(path).exists():
            return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
        return cls()
