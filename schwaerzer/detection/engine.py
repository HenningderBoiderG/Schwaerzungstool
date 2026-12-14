"""Stufe 3: Zusammenführung, Deduplizierung, Weitergabe bekannter Werte, Entscheidungen."""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Optional

from ..config import Config
from ..data import lexicon as lx
from ..models import Category, Decision, Finding, Issue, Segment
from .base import RawMatch
from .ml import anchor_all, detect_spacy, load_spacy, make_llm_detector
from .names import detect_names
from .patterns import detect_by_labels, detect_structured

log = logging.getLogger(__name__)

STRUCTURED = {Category.PHONE, Category.EMAIL, Category.BANK, Category.ID_NUMBER, Category.BIRTHDATE}
REDACTION_CHARS = set("█▇■[]GESCHWÄRZT ")


def _variants_pattern(value: str) -> str:
    """Regex für Namensvarianten: ü<->ue, ö<->oe, ä<->ae, ß<->ss, flexible Leerzeichen."""
    rep = {"ä": "(?:ä|ae)", "ö": "(?:ö|oe)", "ü": "(?:ü|ue)", "Ä": "(?:Ä|Ae|AE)", "Ö": "(?:Ö|Oe|OE)",
           "Ü": "(?:Ü|Ue|UE)", "ß": "(?:ß|ss)"}
    # umgekehrt: ae -> ä
    out = []
    i = 0
    while i < len(value):
        two = value[i:i + 2]
        if two in ("ae", "oe", "ue") and i > 0:
            ch = {"ae": "ä", "oe": "ö", "ue": "ü"}[two]
            out.append(f"(?:{two}|{ch})")
            i += 2
            continue
        if two == "ss":
            out.append("(?:ss|ß)")
            i += 2
            continue
        c = value[i]
        if c.isspace():
            out.append(r"\s+")
            while i + 1 < len(value) and value[i + 1].isspace():
                i += 1
        else:
            out.append(rep.get(c, re.escape(c)))
        i += 1
    return "".join(out)


class DetectionEngine:
    def __init__(self, config: Config, llm_client=None):
        self.cfg = config
        self.issues: list[Issue] = []
        self.nlp = load_spacy(config.spacy_model) if config.use_spacy else None
        self.llm = None
        self.llm_client = llm_client
        self.llm_stats: dict = {}

    # ------------------------------------------------------------------ Kern
    def detect(self, segments: list[Segment], use_llm: bool = True) -> list[Finding]:
        raw: dict[str, list[RawMatch]] = defaultdict(list)
        structured: dict[str, list[RawMatch]] = {}
        for seg in segments:
            if not seg.text.strip():
                continue
            st = detect_structured(seg.text)
            structured[seg.id] = st
            raw[seg.id].extend(st)
            raw[seg.id].extend(detect_names(seg.text, self.cfg.privacy.salutation_include_greeting))
            labels = [v for k, v in seg.context.items() if k in ("label", "row_label", "column_header") and v]
            labels += list(seg.context.get("labels", []))
            if labels:
                raw[seg.id].extend(detect_by_labels(seg.text, labels))
            if self.nlp is not None:
                try:
                    raw[seg.id].extend(detect_spacy(self.nlp, seg.text))
                except Exception:  # pragma: no cover
                    log.warning("spaCy-Erkennung fehlgeschlagen (Segment übersprungen)")
            for term in self.cfg.custom_terms:
                for s, e in anchor_all(seg.text, term):
                    raw[seg.id].append(RawMatch(Category.NAME if " " in term or term[:1].isupper() else Category.ID_NUMBER,
                                                s, e, 1.0, "custom_term", "manual"))

        if use_llm and self.cfg.llm.enabled:
            try:
                self.llm = make_llm_detector(self.cfg.llm, self.llm_client)
                llm_res = self.llm.detect([s for s in segments if s.text.strip()], structured)
                for sid, ms in llm_res.items():
                    raw[sid].extend(ms)
                self.llm_stats = dict(self.llm.stats)
            except Exception as exc:
                self.issues.append(Issue("warning", "llm_failed",
                                         f"KI-Erkennung nicht verfügbar ({_llm_reason(exc)}); "
                                         "es wurden nur lokale Verfahren verwendet.", False))

        seg_by_id = {s.id: s for s in segments}
        findings: list[Finding] = []
        for sid, matches in raw.items():
            seg = seg_by_id[sid]
            for m in self._dedupe(seg.text, matches):
                findings.append(self._to_finding(seg, m))

        if self.cfg.propagate_known_values:
            findings.extend(self._propagate(segments, findings))
            findings = self._final_dedupe(findings, seg_by_id)

        findings = [f for f in findings if self._allowed(f)]
        for f in findings:
            f.decision = self._decide(f)
        return [f for f in findings if f.confidence >= self.cfg.thresholds.minimum]

    # ------------------------------------------------------------------ Hilfen
    def _to_finding(self, seg: Segment, m: RawMatch) -> Finding:
        return Finding(category=m.category, text=seg.text[m.start:m.end], location=seg.loc(m.start, m.end),
                       confidence=round(m.confidence, 3), source=m.source, rule=m.rule)

    def _allowed(self, f: Finding) -> bool:
        if not self.cfg.enabled(f.category):
            return False
        if not f.text.strip() or set(f.text) <= REDACTION_CHARS:
            return False
        for a in self.cfg.allow_list:
            if a and lx.fold(a) == lx.fold(f.text.strip()):
                return False
        return True

    def _decide(self, f: Finding) -> Decision:
        if f.confidence >= self.cfg.thresholds.auto:
            return Decision.AUTO
        return Decision.APPROVED if self.cfg.redact_uncertain else Decision.REVIEW

    @staticmethod
    def _dedupe(text: str, matches: list[RawMatch]) -> list[RawMatch]:
        """Gleiche Kategorie + Überlappung -> eine Fundstelle (Vereinigung, max. Konfidenz).
        Strukturierte Treffer, die vollständig in einem stärkeren strukturierten Treffer anderer
        Kategorie liegen (z. B. Telefonmuster innerhalb einer IBAN), werden verworfen."""
        by_cat: dict[Category, list[RawMatch]] = defaultdict(list)
        for m in matches:
            if m.end > m.start:
                by_cat[m.category].append(m)
        merged: list[RawMatch] = []
        for cat, ms in by_cat.items():
            ms.sort(key=lambda m: (m.start, -m.end))
            cur: Optional[RawMatch] = None
            for m in ms:
                if cur and m.start < cur.end:
                    # Bestätigung durch zweites Verfahren erhöht Konfidenz leicht
                    boost = 0.03 if m.source != cur.source else 0.0
                    conf = min(0.99, max(cur.confidence, m.confidence) + boost)
                    srcs = cur.source if m.source in cur.source.split("+") else f"{cur.source}+{m.source}"
                    rule = cur.rule if m.rule in cur.rule.split("+") else f"{cur.rule}+{m.rule}"
                    cur = RawMatch(cat, cur.start, max(cur.end, m.end), conf, rule, srcs)
                else:
                    if cur:
                        merged.append(cur)
                    cur = RawMatch(m.category, m.start, m.end, m.confidence, m.rule, m.source)
            if cur:
                merged.append(cur)
        result = []
        for m in merged:
            if m.category in STRUCTURED:
                dominated = any(o is not m and o.category in STRUCTURED and o.category != m.category
                                and o.start <= m.start and m.end <= o.end and o.confidence >= m.confidence
                                for o in merged)
                if dominated:
                    continue
            # Telefon-/ID-Treffer innerhalb einer E-Mail verwerfen
            if m.category in (Category.PHONE, Category.ID_NUMBER, Category.NAME) and any(
                    o.category == Category.EMAIL and o.start <= m.start and m.end <= o.end for o in merged):
                continue
            result.append(m)
        return result

    @staticmethod
    def _final_dedupe(findings: list[Finding], seg_by_id: dict[str, Segment]) -> list[Finding]:
        by_seg: dict[str, list[Finding]] = defaultdict(list)
        for f in findings:
            by_seg[f.location.segment_id].append(f)
        out = []
        for sid, fs in by_seg.items():
            text = seg_by_id[sid].text
            fs.sort(key=lambda f: (f.category.value, f.location.start, -f.location.end, -f.confidence))
            kept: list[Finding] = []
            for f in fs:
                dup = next((k for k in kept if k.category == f.category and k.location.start < f.location.end
                            and f.location.start < k.location.end), None)
                if dup is None:
                    kept.append(f)
                    continue
                dup.location.start = min(dup.location.start, f.location.start)
                dup.location.end = max(dup.location.end, f.location.end)
                dup.text = text[dup.location.start:dup.location.end]
                dup.confidence = max(dup.confidence, f.confidence)
                if f.source not in dup.source.split("+"):
                    dup.source = f"{dup.source}+{f.source}"
            out.extend(kept)
        return out

    def _propagate(self, segments: list[Segment], findings: list[Finding]) -> list[Finding]:
        """Alle weiteren Vorkommen sicher erkannter Werte im gesamten Dokument finden."""
        auto = self.cfg.thresholds.auto
        confident = [f for f in findings if f.confidence >= auto and self.cfg.enabled(f.category)]
        patterns: list[tuple[re.Pattern, Category, float, str]] = []
        seen = set()

        def add_pattern(pat: str, cat: Category, conf: float, rule: str, flags=0):
            key = (pat, cat)
            if key in seen:
                return
            seen.add(key)
            patterns.append((re.compile(pat, flags), cat, conf, rule))

        first_name_owners: dict[str, set[str]] = defaultdict(set)
        for f in confident:
            if f.category == Category.NAME:
                tokens = [t for t in re.split(r"\s+", f.text.strip()) if t]
                tokens = [t.rstrip("'’s") if t.endswith(("'s", "’s")) else t for t in tokens]
                full = " ".join(tokens)
                if len(full) >= 3:
                    add_pattern(r"(?<![\w])" + _variants_pattern(full) + r"(?:s|'s|’s|’)?(?![\w])", Category.NAME,
                                0.95, "propagated_full_name")
                    if full.upper() != full:
                        add_pattern(r"(?<![\w])" + re.escape(full.upper()) + r"(?![\w])", Category.NAME, 0.93,
                                    "propagated_full_name_caps")
                words = [t for t in tokens if t[:1].isupper() and len(t) >= 3 and not lx.is_stopword(t)]
                if len(words) >= 2 or (len(words) == 1 and not lx.is_first_name(words[0])):
                    sur = words[-1]
                    conf = 0.72 if sur in lx.AMBIGUOUS_SUR else 0.90
                    add_pattern(r"(?<![\w-])" + _variants_pattern(sur) + r"(?:s|'s|’s|’)?(?![\w-])", Category.NAME,
                                conf, "propagated_surname")
                    for w in words[:-1]:
                        if lx.is_first_name(w):
                            first_name_owners[w].add(sur)
            elif f.category == Category.EMAIL:
                add_pattern(r"(?<![\w.+-])" + re.escape(f.text.strip()) + r"(?![\w-])", Category.EMAIL, 0.97,
                            "propagated_email", re.IGNORECASE)
            elif f.category in (Category.PHONE, Category.BANK, Category.ID_NUMBER):
                compact = re.sub(r"[\s./()\-–]", "", f.text)
                if len(compact) >= 6:
                    sep = r"[\s./()\-–]*"
                    if compact.startswith("+49"):
                        alt = "0" + compact[3:]
                        pat = "(?:" + sep.join(re.escape(c) for c in compact) + "|" + sep.join(
                            re.escape(c) for c in alt) + ")"
                    else:
                        pat = sep.join(re.escape(c) for c in compact)
                    add_pattern(r"(?<![\w])" + pat + r"(?![\w])", f.category, 0.95, "propagated_value", re.IGNORECASE)
            elif f.category == Category.ADDRESS and len(f.text.strip()) >= 6:
                add_pattern(r"(?<![\w])" + _variants_pattern(f.text.strip()) + r"(?![\w])", Category.ADDRESS, 0.92,
                            "propagated_address")
        for fn, owners in first_name_owners.items():
            if len(owners) == 1:
                conf = 0.70 if fn in lx.AMBIGUOUS_FIRST else 0.82
            else:
                conf = 0.65
            add_pattern(r"(?<![\w-])" + _variants_pattern(fn) + r"(?![\w-])", Category.NAME, conf,
                        "propagated_first_name")

        new: list[Finding] = []
        existing: dict[str, list[tuple[int, int, Category]]] = defaultdict(list)
        for f in findings:
            existing[f.location.segment_id].append((f.location.start, f.location.end, f.category))
        for seg in segments:
            for rx, cat, conf, rule in patterns:
                for m in rx.finditer(seg.text):
                    s, e = m.start(), m.end()
                    if any(a < e and s < b and c == cat for a, b, c in existing[seg.id]):
                        continue
                    existing[seg.id].append((s, e, cat))
                    new.append(Finding(category=cat, text=seg.text[s:e], location=seg.loc(s, e), confidence=conf,
                                       source="propagation", rule=rule))
        return new


def _llm_reason(exc: Exception) -> str:
    """Eigene LLMError-Texte sind inhaltsfrei und werden angezeigt; sonst nur Typ (+ HTTP-Status)."""
    from .ml import LLMError
    if isinstance(exc, LLMError):
        return str(exc)
    status = getattr(exc, "status_code", None)
    return f"{type(exc).__name__}" + (f", HTTP {status}" if status else "")
