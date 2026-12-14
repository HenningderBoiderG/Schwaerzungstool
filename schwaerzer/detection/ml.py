"""Stufe 2: Optionale KI-/NLP-gestützte Erkennung.

* spaCy (lokal, optional): Named-Entity-Recognition für Personen (PER).
* Claude API (extern, optional, standardmäßig AUS): kontextabhängige Erkennung.

Grundsätze für die KI-Erkennung:
* Das Modell liefert nur Textstellen; jede Fundstelle wird lokal per exakter Suche im
  Originalsegment verankert. Nicht auffindbare Angaben werden verworfen (keine "erfundenen" Treffer).
* Übertragen werden nur Textsegmente (keine Dateien), auf Wunsch mit vorab maskierten
  strukturierten Daten (E-Mail, IBAN, Telefon …).
* Die eigentliche Schwärzung erfolgt nie durch das Modell, sondern durch die Dokumentverarbeitung.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Iterable, Optional

from ..config import LLMConfig
from ..models import Category, Segment
from .base import RawMatch

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------- spaCy
_SPACY_CACHE: dict[str, object] = {}


def load_spacy(model: str):
    if model in _SPACY_CACHE:
        return _SPACY_CACHE[model]
    nlp = None
    try:
        import spacy  # type: ignore
        for name in (model, "de_core_news_lg", "de_core_news_md", "de_core_news_sm"):
            try:
                nlp = spacy.load(name, disable=["lemmatizer", "tagger", "parser"])
                break
            except Exception:
                continue
    except Exception:
        nlp = None
    _SPACY_CACHE[model] = nlp
    return nlp


def detect_spacy(nlp, text: str) -> list[RawMatch]:
    from ..data import lexicon as lx
    out = []
    if nlp is None or not text.strip():
        return out
    doc = nlp(text[:200_000])
    for ent in doc.ents:
        if ent.label_ not in ("PER", "PERSON"):
            continue
        val = ent.text.strip()
        if len(val) < 3 or lx.is_stopword(val) or not val[0].isupper():
            continue
        tokens = val.split()
        conf = 0.78
        if any(lx.is_first_name(t) for t in tokens) or any(lx.is_known_surname(t) for t in tokens):
            conf = 0.88
        out.append(RawMatch(Category.NAME, ent.start_char, ent.start_char + len(ent.text.rstrip()), conf,
                            "spacy_per", "spacy"))
    return out


# ---------------------------------------------------------------------------- Claude
LLM_CATEGORIES = {
    "name": Category.NAME,
    "salutation": Category.SALUTATION,
    "address": Category.ADDRESS,
    "birthdate": Category.BIRTHDATE,
    "id_number": Category.ID_NUMBER,
    "phone": Category.PHONE,
    "email": Category.EMAIL,
    "bank": Category.BANK,
}

SYSTEM_PROMPT = """Du bist ein Prüfwerkzeug für den Datenschutz in deutschen Geschäftsdokumenten.
Aufgabe: Finde personenbezogene Angaben natürlicher Personen in den nummerierten Textsegmenten.

Kategorien:
- name: Vor- und/oder Nachnamen natürlicher Personen in jeder Schreibweise und grammatischen Form (z. B. "Müllers",
  "Mueller", Doppelnamen, Namen mit Adelsprädikat), auch einzelne Vor- oder Nachnamen, wenn sie erkennbar eine Person
  bezeichnen. Keine Firmen-, Produkt-, Orts- oder Straßennamen (außer sie bestehen aus einem Personennamen und
  bezeichnen die Person).
- salutation: Anrede mit Personenbezug, z. B. "Sehr geehrter Herr Dr. Schmidt", "Frau Schneider", "Herrn Max Muster".
- address: Privat- oder Postanschriften einer Person (Straße + Hausnummer, PLZ + Ort, Postfach).
- birthdate: Geburtsdaten.
- id_number: persönliche Kennnummern (Kunden-, Personal-, Versicherten-, Ausweis-, Steuer-, Sozialversicherungsnummer …).
- phone, email, bank: nur falls im Klartext vorhanden und nicht maskiert.

Regeln:
- Gib jede Fundstelle mit dem EXAKTEN Text so zurück, wie er im Segment steht (zeichengenau, ohne Ergänzungen).
- Erfinde nichts, vermute nichts, ergänze keine Namen. Gib nur zurück, was wörtlich im Segment steht.
- Platzhalter wie [EMAIL], [TELEFON], [IBAN] sind bereits behandelt und gehören nicht in die Antwort.
- confidence: 0.0–1.0, wie sicher es sich um eine personenbezogene Angabe dieser Kategorie handelt.
- Wenn nichts gefunden wird, gib eine leere Liste zurück."""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "segment": {"type": "integer"},
                    "text": {"type": "string"},
                    "category": {"type": "string", "enum": sorted(LLM_CATEGORIES)},
                    "confidence": {"type": "number"},
                },
                "required": ["segment", "text", "category", "confidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["findings"],
    "additionalProperties": False,
}


class LLMError(RuntimeError):
    pass


class ClaudeDetector:
    """Kontextabhängige Erkennung über die Claude API (Anthropic Python SDK)."""

    def __init__(self, cfg: LLMConfig, client=None):
        self.cfg = cfg
        self.client = client
        self.stats = {"requests": 0, "returned": 0, "anchored": 0, "discarded_not_found": 0, "refusals": 0}

    def _get_client(self):
        if self.client is None:
            try:
                import anthropic
            except ImportError as exc:  # pragma: no cover
                raise LLMError("Paket 'anthropic' ist nicht installiert") from exc
            # Zugangsdaten: ANTHROPIC_API_KEY oder 'ant auth login' (wird vom SDK automatisch gelesen)
            self.client = anthropic.Anthropic(timeout=self.cfg.timeout_s)
        return self.client

    @staticmethod
    def _mask(text: str, structured: list[RawMatch]) -> str:
        placeholder = {Category.EMAIL: "[EMAIL]", Category.PHONE: "[TELEFON]", Category.BANK: "[BANK]",
                       Category.ID_NUMBER: "[ID]", Category.BIRTHDATE: "[DATUM]"}
        spans = sorted((m for m in structured if m.category in placeholder and m.confidence >= 0.8),
                       key=lambda m: m.start)
        out, pos = [], 0
        for m in spans:
            if m.start < pos:
                continue
            out.append(text[pos:m.start])
            out.append(placeholder[m.category])
            pos = m.end
        out.append(text[pos:])
        return "".join(out)

    def _batches(self, items: list[tuple[int, str]]) -> Iterable[list[tuple[int, str]]]:
        batch, size = [], 0
        for idx, txt in items:
            if size + len(txt) > self.cfg.max_chars_per_request and batch:
                yield batch
                batch, size = [], 0
            batch.append((idx, txt[: self.cfg.max_chars_per_request]))
            size += len(txt)
        if batch:
            yield batch

    def _call(self, batch: list[tuple[int, str]]) -> list[dict]:
        client = self._get_client()
        content = "\n\n".join(f"<segment id=\"{idx}\">\n{txt}\n</segment>" for idx, txt in batch)
        self.stats["requests"] += 1
        response = client.beta.messages.create(
            model=self.cfg.model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM_PROMPT,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
            messages=[{"role": "user", "content": content}],
        )
        if getattr(response, "stop_reason", None) == "refusal":
            self.stats["refusals"] += 1
            raise LLMError("KI-Anfrage wurde vom Modell abgelehnt (refusal)")
        if getattr(response, "stop_reason", None) == "max_tokens":
            raise LLMError("KI-Antwort abgeschnitten (max_tokens)")
        text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError("KI-Antwort war kein gültiges JSON") from exc
        return list(data.get("findings", []))

    def detect(self, segments: list[Segment], structured: dict[str, list[RawMatch]]) -> dict[str, list[RawMatch]]:
        """Gibt pro Segment-ID verankerte Treffer zurück."""
        items = []
        for idx, seg in enumerate(segments):
            if not re.search(r"[A-ZÄÖÜ][a-zäöüß]", seg.text):
                continue
            txt = self._mask(seg.text, structured.get(seg.id, [])) if self.cfg.mask_structured_before_sending \
                else seg.text
            items.append((idx, txt))
        results: dict[str, list[RawMatch]] = {}
        for batch in self._batches(items):
            for f in self._call(batch):
                self.stats["returned"] += 1
                try:
                    seg = segments[int(f["segment"])]
                except (KeyError, ValueError, IndexError, TypeError):
                    self.stats["discarded_not_found"] += 1
                    continue
                cat = LLM_CATEGORIES.get(str(f.get("category")))
                value = str(f.get("text", "")).strip()
                if not cat or len(value) < 2 or value.startswith("["):
                    self.stats["discarded_not_found"] += 1
                    continue
                anchors = anchor_all(seg.text, value)
                if not anchors:
                    self.stats["discarded_not_found"] += 1  # nicht wörtlich vorhanden -> verwerfen
                    continue
                conf = max(0.0, min(0.95, float(f.get("confidence", 0.5))))
                for s, e in anchors:
                    self.stats["anchored"] += 1
                    results.setdefault(seg.id, []).append(RawMatch(cat, s, e, conf, "llm", "llm"))
        return results


def anchor_all(haystack: str, needle: str) -> list[tuple[int, int]]:
    """Alle wortgrenzen-respektierenden Vorkommen; Leerraum flexibel (auch Zeilenumbrüche)."""
    parts = [re.escape(p) for p in needle.split()]
    if not parts:
        return []
    pattern = r"(?<![\w])" + r"\s+".join(parts) + r"(?![\w])"
    return [(m.start(), m.end()) for m in re.finditer(pattern, haystack)]


def make_llm_detector(cfg: LLMConfig, client=None) -> Optional[ClaudeDetector]:
    if not cfg.enabled:
        return None
    if cfg.provider != "anthropic":
        raise LLMError(f"Unbekannter KI-Anbieter: {cfg.provider}")
    return ClaudeDetector(cfg, client)
