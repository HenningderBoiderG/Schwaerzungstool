"""Stufe 1b: Lokale, regel- und lexikonbasierte Erkennung deutscher Personennamen und Anreden.

Verfahren (alle lokal, ohne externe Dienste):
  A  Anreden:      (Grußformel) + Herr/Herrn/Frau/… + (Titel)* + (Rolle) + Name
  B  Vornamen:     bekannter Vorname + (weitere Vornamen) + (Partikel) + Nachname
  C  Signaturen:   Grußformel ("Mit freundlichen Grüßen", "i. A.") + Namenszeile
  D  Beschriftung: "Ansprechpartner: …", "Name: …", "Geschäftsführer: …", "geb. …"
  E  Listen:       "Nachname, Vorname"
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..data import lexicon as lx
from ..models import Category
from .base import RawMatch

L = "A-Za-zÄÖÜäöüßÀ-ÖØ-öø-ÿ"
UP = "A-ZÄÖÜÀ-ÖØ-Þ"
LOW = "a-zäöüßà-öø-ÿ"

TITLE_PATTERN = (
    r"(?:Prof\.(?:\s?Dr\.)?|Professor(?:in)?|Dr\.-Ing\.|Dr\.\s?(?:med\.\s?dent\.|med\.|rer\.\s?nat\.|rer\.\s?pol\.|phil\.|"
    r"jur\.|iur\.|oec\.|theol\.|h\.\s?c\.|habil\.|sc\.\s?hum\.|vet\.|med\.\s?vet\.|ing\.)*|Dr\.|PD|Priv\.-Doz\.|"
    r"Dipl\.-(?:Ing|Kfm|Kffr|Kff|Inf|Psych|Betriebsw|Volksw|Päd|Math|Phys|Chem|Biol|Jur|Wirt\.-Ing|Soz\.-Päd|Hdl|Oec)\."
    r"(?:\s?\((?:FH|TU|Univ\.?|BA)\))?|Mag\.(?:\s?(?:rer\.\s?nat\.|phil\.|iur\.))?|Ing\.|MBA|M\.\s?Sc\.|B\.\s?Sc\.|"
    r"M\.\s?A\.|B\.\s?A\.|LL\.\s?M\.|M\.\s?Eng\.|B\.\s?Eng\.|RA|RAin|StB|WP|Notar(?:in)?|Rechtsanw(?:alt|ältin)|"
    r"(?:med\.\s?dent|med|rer\.\s?nat|rer\.\s?pol|phil|jur|iur|oec|theol|h\.\s?c|habil|vet|dent)\.)"
)
NAME_TOKEN = rf"[{UP}][{L}'’]*[{LOW}](?:-[{UP}][{L}'’]*[{LOW}])*"
CAPS_TOKEN = rf"[{UP}]{{2,}}(?:-[{UP}]{{2,}})*"
PARTICLES = {"von", "van", "de", "der", "den", "dem", "di", "da", "du", "del", "della", "zu", "vom", "zum", "ten", "ter",
             "la", "le", "el", "al", "bin", "ibn", "mac", "zur", "y", "dos", "das", "af"}

TOKEN_RE = re.compile(
    rf"(?P<title>{TITLE_PATTERN})(?![{L}])"
    rf"|(?P<sal>Herrn|Herr|Frau|Fr\.|Hr\.|Hrn\.|Frl\.|Fräulein|Mrs?\.|Ms\.)(?![{L}])"
    rf"|(?P<word>{NAME_TOKEN}|{CAPS_TOKEN}|[{L}]+(?:-[{L}]+)*)"
    r"|(?P<nl>\n)|(?P<sp>[ \t ]+)|(?P<punct>[^\s])"
)


@dataclass
class Tok:
    kind: str   # title, sal, word, nl, sp, punct
    text: str
    start: int
    end: int

    @property
    def is_name_like(self) -> bool:
        if self.kind != "word":
            return False
        t = self.text
        if lx.is_stopword(t):
            return False
        if re.fullmatch(NAME_TOKEN, t):
            return len(t) >= 2
        return False

    @property
    def is_caps_name(self) -> bool:
        return self.kind == "word" and bool(re.fullmatch(CAPS_TOKEN, self.text)) and len(self.text) >= 2 \
            and not lx.is_stopword(self.text.capitalize())


def tokenize(text: str) -> list[Tok]:
    toks = []
    for m in TOKEN_RE.finditer(text):
        kind, val, s, e = m.lastgroup, m.group(), m.start(), m.end()
        if kind == "title":
            stripped = val.rstrip()
            e -= len(val) - len(stripped)
            val = stripped
        toks.append(Tok(kind, val, s, e))
    return toks


class _Stream:
    """Hilfsklasse: Tokens ohne Leerzeichen, mit Info über Zeilenumbrüche dazwischen."""

    def __init__(self, toks: list[Tok]):
        self.toks = [t for t in toks if t.kind not in ("sp", "nl")]

    def __len__(self):
        return len(self.toks)

    def __getitem__(self, i):
        return self.toks[i] if 0 <= i < len(self.toks) else None


def _gap(text: str, a: Tok, b: Tok) -> str:
    return text[a.end:b.start]


def _horizontal(text: str, a: Tok, b: Tok) -> bool:
    g = _gap(text, a, b)
    return g != "" and "\n" not in g and g.strip() == ""


def _soft(text: str, a: Tok, b: Tok) -> bool:
    """Leerraum mit höchstens einem Zeilenumbruch (mehrzeilige Namen)."""
    g = _gap(text, a, b)
    return g != "" and g.strip() == "" and g.count("\n") <= 1


def _parse_name(text: str, st: _Stream, i: int, allow_newline_first: bool = False,
                require_known_first: bool = False) -> tuple[int, int, int, bool, bool] | None:
    """Parst ab Index i (Wort-Token) einen Namen.

    Rückgabe: (start, end, next_index, has_known_first, has_surname) oder None.
    Regel: Folgen Vornamen, wird der anschließende Nachname mitgenommen; sonst nur ein Token (Nachname).
    """
    t = st[i]
    if t is None or t.kind != "word":
        return None
    if not (t.is_name_like or (t.is_caps_name and lx.is_first_name(t.text.capitalize()))):
        if not (t.is_caps_name and len(t.text) >= 3):
            return None
    first_known = lx.is_first_name(t.text) or (t.is_caps_name and lx.is_first_name(t.text.title()))
    if require_known_first and not first_known:
        return None
    start, end, j = t.start, t.end, i + 1
    has_surname = not first_known
    if first_known:
        # weitere Vornamen
        while st[j] is not None and st[j].kind == "word" and lx.is_first_name(st[j].text) \
                and _horizontal(text, st[j - 1], st[j]) and st[j].is_name_like:
            # "Anna Lena Meyer": nur weiter, wenn danach noch ein Namenstoken folgt
            nxt = st[j + 1]
            if nxt is not None and nxt.kind == "word" and (nxt.is_name_like or nxt.is_caps_name) \
                    and _horizontal(text, st[j], nxt):
                end, j = st[j].end, j + 1
            else:
                break
        # Partikel (von, van der, …)
        k = j
        while st[k] is not None and st[k].kind == "word" and st[k].text.lower() in PARTICLES \
                and st[k].text[0].islower() and _horizontal(text, st[k - 1], st[k]):
            k += 1
        cand = st[k]
        sep_ok = cand is not None and (_horizontal(text, st[k - 1], cand) or _soft(text, st[k - 1], cand))
        if cand is not None and sep_ok and (cand.is_name_like or cand.is_caps_name) and not lx.is_role_word(cand.text):
            end, j = cand.end, k + 1
            has_surname = True
    else:
        # Nachname mit Partikel davor wird vom Aufrufer behandelt; hier ggf. "Müller-Lüdenscheidt" als ein Token
        pass
    return start, end, j, first_known, has_surname


def _particle_start(text: str, st: _Stream, i: int) -> int:
    """Erweitert Start um vorangestellte Partikel: 'von Weizsäcker'."""
    j = i - 1
    start = st[i].start
    while st[j] is not None and st[j].kind == "word" and st[j].text.lower() in PARTICLES and st[j].text[0].islower() \
            and _horizontal(text, st[j], st[j + 1]):
        start = st[j].start
        j -= 1
    return start


GREETING_RE = re.compile(
    r"(?:(?:Sehr\s+)?[Gg]eehrte[rns]?|Liebe[rns]?|Hallo|Guten\s+(?:Tag|Morgen|Abend)|Grüß\s+Gott|Servus|Moin|Hi|Dear|"
    r"Hello|An|z\.\s?Hd\.?|zu\s+Händen(?:\s+von)?|c/o)[ \t]*$", re.IGNORECASE)
FIRSTNAME_GREETING_RE = re.compile(r"(?:Liebe[rs]?|Hallo|Hi|Dear|Hello|Moin|Servus|Guten\s+(?:Tag|Morgen|Abend))[ \t]+$")
CLOSING_RE = re.compile(
    r"(?:Mit\s+(?:freundlichen|besten|herzlichen|kollegialen|lieben)\s+Gr(?:ü|ue|u)(?:ß|ss)en|Mit\s+freundlichem\s+"
    r"Gru(?:ß|ss)|(?:Freundliche|Viele|Beste|Herzliche|Liebe|Schöne|Sonnige)\s+Gr(?:ü|ue)(?:ß|ss)e(?:\s+aus\s+[^\n]+)?|"
    r"Hochachtungsvoll|MfG|LG|VG|Gru(?:ß|ss)|Best\s+regards|Kind\s+regards|Regards|Sincerely|Yours\s+sincerely|Cheers|"
    r"i\.\s?A\.|i\.\s?V\.|ppa\.|gez\.|Unterschrift\s*:)[ \t]*[,.!]?", re.IGNORECASE)
LABEL_INLINE_RE = re.compile(
    r"(?:(?<![\w])(?:Name|Vorname|Nachname|Familienname|Geburtsname|Ansprechpartner(?:in)?|Kontaktperson|Kontakt|"
    r"Sachbearbeiter(?:in)?|Bearbeiter(?:in)?|Verfasser(?:in)?|Unterzeichner(?:in)?|Mitarbeiter(?:in)?|Kunde|Kundin|"
    r"Empfänger(?:in)?|Absender(?:in)?|Antragsteller(?:in)?|Patient(?:in)?|Mieter(?:in)?|Vermieter(?:in)?|Inhaber(?:in)?|"
    r"Geschäftsführer(?:in)?|Geschäftsführung|Vorstand|Vorsitzende[r]?|Vertreten\s+durch|Verantwortlich(?:\s+i\.\s?S\.\s?d\.[^:]*)?|"
    r"Auftraggeber(?:in)?|Teilnehmer(?:in)?|Bewerber(?:in)?|Prokurist(?:in)?|Datenschutzbeauftragte[r]?|"
    r"Contact|Author|Assignee)\s*:[ \t]*"
    r"|(?<![\w])(?:geb\.|geborene?|verw\.|verwitwete?|z\.\s?Hd\.?|zu\s+Händen(?:\s+von)?|c/o)[ \t]+)", re.IGNORECASE)


def detect_names(text: str, include_greeting: bool = True) -> list[RawMatch]:
    out: list[RawMatch] = []
    toks = tokenize(text)
    st = _Stream(toks)
    covered: list[tuple[int, int]] = []

    def add(cat, s, e, conf, rule):
        out.append(RawMatch(cat, s, e, conf, rule, "names"))
        if cat == Category.NAME:
            covered.append((s, e))

    # --- A: Anreden -------------------------------------------------------------------------
    i = 0
    while i < len(st):
        t = st[i]
        if t.kind != "sal":
            i += 1
            continue
        sal_start = t.start
        j = i + 1
        # "Herrn/Frau", "Frau und Herrn"
        while st[j] is not None and st[j + 1] is not None and st[j].text in ("/", "und", "&", "u.") \
                and st[j + 1].kind == "sal":
            j += 2
        # Zeilenumbruch nach Anrede erlaubt (Anschriftenfeld)
        titles_end = None
        while st[j] is not None and st[j].kind == "title" and _soft(text, st[j - 1], st[j]):
            titles_end = st[j].end
            j += 1
        while st[j] is not None and st[j].kind == "word" and lx.is_role_word(st[j].text) and _soft(text, st[j - 1], st[j]):
            j += 1
        while st[j] is not None and st[j].kind == "title" and _soft(text, st[j - 1], st[j]):
            j += 1
        nt = st[j]
        if nt is None or not _soft(text, st[j - 1], nt):
            i += 1
            continue
        # "Frau" als Substantiv ("die Frau des …") -> folgt kein Namenstoken
        if nt.kind == "word" and nt.text.lower() in PARTICLES and nt.text[0].islower():
            k = j
            while st[k] is not None and st[k].kind == "word" and st[k].text.lower() in PARTICLES:
                k += 1
            if st[k] is not None and st[k].is_name_like:
                parsed = (nt.start, st[k].end, k + 1, False, True)
            else:
                i += 1
                continue
        else:
            parsed = _parse_name(text, st, j)
        if not parsed:
            i += 1
            continue
        ns, ne, nj, known_first, _ = parsed
        if t.text == "Frauen" and not known_first:
            i += 1
            continue
        # Genitiv-s / Apostroph einschließen
        m = re.match(r"(?:'s|’s|’|')", text[ne:ne + 2])
        if m:
            ne += len(m.group())
        conf = 0.97 if (known_first or titles_end) else 0.94
        if not known_first and lx.is_stopword(text[ns:ne]):
            i += 1
            continue
        add(Category.NAME, ns, ne, conf, "salutation_name")
        sal_s = sal_start
        if include_greeting:
            line_start = text.rfind("\n", 0, sal_start) + 1
            gm = GREETING_RE.search(text[line_start:sal_start])
            if gm:
                sal_s = line_start + gm.start()
        add(Category.SALUTATION, sal_s, ne, conf, "salutation")
        i = nj
    # Vorname nach Grußformel ohne Herr/Frau: "Liebe Anna", "Hallo Max Mustermann"
    for k, t in enumerate(st.toks):
        if t.kind == "word" and lx.is_first_name(t.text) and t.text[0].isupper():
            line_start = text.rfind("\n", 0, t.start) + 1
            gm = FIRSTNAME_GREETING_RE.search(text[line_start:t.start])
            if gm:
                parsed = _parse_name(text, st, k)
                if parsed:
                    ns, ne = parsed[0], parsed[1]
                    add(Category.NAME, ns, ne, 0.92, "greeting_firstname")
                    add(Category.SALUTATION, line_start + gm.start() if include_greeting else ns, ne, 0.90,
                        "greeting_salutation")

    # --- B: bekannte Vornamen + Nachname -----------------------------------------------------
    k = 0
    while k < len(st):
        t = st[k]
        if t.kind == "word" and (lx.is_first_name(t.text) or (t.is_caps_name and lx.is_first_name(t.text.title()))):
            if t.kind == "word" and not t.text[0].isupper():
                k += 1
                continue
            parsed = _parse_name(text, st, k, require_known_first=True)
            if parsed:
                ns, ne, nj, _, has_surname = parsed
                if has_surname:
                    surname = text[ns:ne].split()[-1]
                    if lx.is_known_surname(surname):
                        conf = 0.97
                    else:
                        conf = 0.90
                    if t.text in lx.AMBIGUOUS_FIRST:
                        conf -= 0.08
                    if t.is_caps_name:
                        conf -= 0.05
                    add(Category.NAME, ns, ne, conf, "firstname_surname")
                    k = nj
                    continue
                else:
                    # Vorname allein – unsicher
                    prev = st[k - 1]
                    sentence_start = prev is None or prev.text in (".", "!", "?", ":") or "\n" in _gap(text, prev, t)
                    conf = 0.60 if (t.text in lx.AMBIGUOUS_FIRST or sentence_start) else 0.68
                    if t.is_caps_name:
                        conf = 0.5
                    add(Category.NAME, ns, ne, conf, "firstname_only")
        k += 1

    # --- C: Signaturen ------------------------------------------------------------------------
    for m in CLOSING_RE.finditer(text):
        pos = m.end()
        # bis zu 3 Zeilen weiter nach einer Namenszeile suchen
        for _ in range(3):
            nl = text.find("\n", pos)
            line_s = pos if text[pos:pos + 1] not in ("\n",) else pos
            seg_end = len(text) if nl == -1 else nl
            line = text[line_s:seg_end]
            if line.strip() == "" or line.strip() in (",", "."):
                if nl == -1:
                    break
                pos = nl + 1
                continue
            sub = tokenize(line)
            sub_st = _Stream(sub)
            idx = 0
            while sub_st[idx] is not None and (sub_st[idx].kind in ("title", "punct") and sub_st[idx].text != ","):
                idx += 1
            parsed = _parse_name(line, sub_st, idx)
            if parsed:
                ns, ne, nj, known_first, has_surname = parsed
                # Nachname nach unbekanntem Vornamen: "Jörgen Abelsen" -> zweites Namenstoken mitnehmen
                if not known_first and sub_st[nj] is not None and sub_st[nj].is_name_like \
                        and _horizontal(line, sub_st[nj - 1], sub_st[nj]):
                    ne = sub_st[nj].end
                    nj += 1
                    two = True
                else:
                    two = known_first and has_surname
                rest = line[ne:].strip()
                plausible_end = rest == "" or rest[0] in ",(|/–-" or len(rest) < 3
                n_tokens = len(line[ns:ne].split())
                if plausible_end and (known_first or two or lx.is_known_surname(line[ns:ne])):
                    conf = 0.96 if (known_first and has_surname) else (0.88 if two or n_tokens >= 2 else 0.72)
                    add(Category.NAME, line_s + ns, line_s + ne, conf, "signature")
            break

    # --- D: Beschriftungen ("Ansprechpartner: Max Mustermann", "geb. Müller") -------------------
    for m in LABEL_INLINE_RE.finditer(text):
        pos = m.end()
        line_end = text.find("\n", pos)
        line_end = len(text) if line_end == -1 else line_end
        line = text[pos:line_end]
        sub_st = _Stream(tokenize(line))
        idx = 0
        while sub_st[idx] is not None and (sub_st[idx].kind in ("title", "sal")):
            idx += 1
        parsed = _parse_name(line, sub_st, idx)
        if not parsed:
            continue
        ns, ne, nj, known_first, has_surname = parsed
        if not known_first and sub_st[nj] is not None and sub_st[nj].is_name_like \
                and _horizontal(line, sub_st[nj - 1], sub_st[nj]):
            ne = sub_st[nj].end
        conf = 0.95 if known_first else 0.88
        add(Category.NAME, pos + ns, pos + ne, conf, "label_inline")

    # --- E: "Mustermann, Max" -------------------------------------------------------------------
    for k, t in enumerate(st.toks):
        if t.kind == "word" and t.is_name_like and st[k + 1] is not None and st[k + 1].text == "," \
                and st[k + 2] is not None and lx.is_first_name(st[k + 2].text) and st[k + 2].text[0].isupper() \
                and _horizontal(text, st[k + 1], st[k + 2]) and text[t.end:st[k + 1].start] == "":
            s = _particle_start(text, st, k)
            conf = 0.93 if lx.is_known_surname(t.text) else 0.85
            add(Category.NAME, s, st[k + 2].end, conf, "surname_comma_firstname")
    return out
