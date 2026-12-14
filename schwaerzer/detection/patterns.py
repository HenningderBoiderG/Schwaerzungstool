"""Stufe 1: Regelbasierte Erkennung strukturierter Daten mit Prüfziffernvalidierung."""
from __future__ import annotations

import re
from typing import Iterable

from ..models import Category
from .base import RawMatch, trim_span
from .validators import (IBAN_LENGTHS, bic_plausible, credit_card_brand, iban_valid, id_card_valid, luhn_valid,
                         steuer_id_valid, svnr_valid)

try:  # optional, aber empfohlen
    import phonenumbers
    from phonenumbers import Leniency, PhoneNumberMatcher
except Exception:  # pragma: no cover
    phonenumbers = None

F = re.IGNORECASE
UL = "A-Za-zÄÖÜäöüßÀ-ÖØ-öø-ÿ"

# ---------------------------------------------------------------- E-Mail
EMAIL_RE = re.compile(rf"(?<![\w.%+\-])[\w.%+\-]*[{UL}0-9_]@[{UL}0-9](?:[{UL}0-9\-]*[{UL}0-9])?"
                      rf"(?:\.[{UL}0-9](?:[{UL}0-9\-]*[{UL}0-9])?)*\.[A-Za-z]{{2,24}}(?![\w\-])")
EMAIL_OBF_RE = re.compile(
    rf"(?<![\w.])[\w.%+\-]+\s*(?:\(at\)|\[at\]|\{{at\}}|\(ät\)|\[ät\]|\s\(?@\)?\s)\s*[\w\-]+"
    rf"(?:\s*(?:\(dot\)|\[dot\]|\(punkt\)|\[punkt\]|\.)\s*[\w\-]+)+", F)

# ---------------------------------------------------------------- Telefon
PHONE_LABEL = (r"(?:Tel(?:efon)?(?:nummer)?|Tel\.?-?Nr|Rufnummer|Fon|Phone|Ph|Fax|Telefax|Mobil(?:telefon|funk)?|Mob|"
               r"Handy|Mobile|Cell|Durchwahl|DW|Zentrale|Hotline|Whats[Aa]pp|Signal|☎|✆|📞|T|F|M)")
PHONE_LABELED_RE = re.compile(
    rf"(?<![{UL}]){PHONE_LABEL}\.?\s*(?:\(?(?:privat|gesch(?:äftlich|\.)|dienstl(?:ich|\.)|mobil)\)?)?\s*[:.]?\s*"
    r"(?P<num>(?:\+|00)?\(?\d[\d \t()./\-–]{3,22}\d)", F)
PHONE_GENERIC_RE = re.compile(r"(?<![\w+/.,-])(?P<num>(?:\+|00)\s?\d{1,3}[\s./\-]?(?:\(0\)\s?)?\d[\d \t()./\-–]{4,18}\d"
                              r"|\(?0\d{2,5}\)?[\s./\-–]{0,3}\d[\d \t./\-–]{3,14}\d)(?![\w,.]\d|\d)")
DATE_LIKE_RE = re.compile(r"^\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$")
NON_PHONE_CONTEXT = re.compile(r"(?:Rechnungs?|Re\.?|Auftrags?|Bestell|Kunden|Vertrags|Akten|Az|Steuer|St|Ust|"
                               r"Artikel|Art|Belegs?|Vorgangs?|Ticket|Policen?|Versicherungs|Konto|Kto|BLZ|IBAN|"
                               r"Personal|Mitglieds|Ausweis|Pass)[\s.\-]*(?:nummer|nr\.?|no\.?|id|zeichen)?\s*[:.#]?\s*$",
                               F)

# ---------------------------------------------------------------- Bank
IBAN_RE = re.compile(r"(?<![A-Z0-9])(?P<cc>[A-Z]{2})(?P<chk>\d{2})(?P<rest>(?:[ \t]?[A-Z0-9]){10,32})", F)
BIC_RE = re.compile(r"(?<![A-Za-z0-9])(?P<bic>[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)(?![A-Za-z0-9])")
BIC_LABEL_RE = re.compile(r"(?:BIC|SWIFT(?:-?Code)?|Swift)\s*[:.]?\s*$", F)
CARD_RE = re.compile(r"(?<![\d])(?P<num>\d(?:[ \-]?\d){12,18})(?!\d)")
KONTO_RE = re.compile(r"(?:Konto(?:-?nummer|-?nr\.?)?|Kto\.?(?:-?Nr\.?)?|Account(?:\s?No\.?)?)\s*[:.]?\s*"
                      r"(?P<num>\d[\d ]{3,12}\d)(?!\d)", F)
BLZ_RE = re.compile(r"(?:BLZ|Bankleitzahl)\s*[:.]?\s*(?P<num>\d{3}\s?\d{3}\s?\d{2})(?!\d)", F)
CARD_LABEL_RE = re.compile(r"(?:Kreditkart|Karten-?(?:nummer|nr)|Card|Visa|Master|Amex|Kartennr)", F)

# ---------------------------------------------------------------- IDs
STEUER_ID_LABEL = r"(?:Steuer-?\s?ID|Steuer-?Identifikationsnummer|Steuerliche\s+Identifikationsnummer|IdNr\.?|Identifikationsnummer|TIN)"
STEUER_ID_RE = re.compile(r"(?<!\d)(?P<num>[1-9]\d(?:[ ]?\d){9})(?!\d)")
STEUERNUMMER_RE = re.compile(r"(?:Steuer-?\s?(?:nummer|nr\.?)|St\.?-?\s?Nr\.?)\s*[:.]?\s*"
                             r"(?P<num>\d{2,3}/\d{3,4}/\d{4,5}|\d{3}\s?\d{3}\s?\d{5}|\d{13})", F)
SVNR_RE = re.compile(r"(?<![A-Za-z0-9])(?P<num>\d{2}[ ]?\d{6}[ ]?[A-Za-z][ ]?\d{2}[ ]?\d)(?![A-Za-z0-9])")
ID_CARD_RE = re.compile(r"(?<![A-Za-z0-9])(?P<num>[CFGHJKLMNPRTVWXYZ0-9]{9}\d)(?![A-Za-z0-9])")
ID_CARD_LABEL_RE = re.compile(r"(?:Personalausweis|Ausweis|Reisepass|Pass|Dokument)[\s\-]*(?:nummer|nr\.?|no\.?)?\s*[:.]?\s*$", F)
KVNR_RE = re.compile(r"(?:Krankenversicherten|Versicherten|KV)[\s\-]*(?:nummer|nr\.?)\s*[:.]?\s*(?P<num>[A-Z]\d{9})", F)
DRIVER_RE = re.compile(r"F(?:ü|ue)hrerschein[\s\-]*(?:nummer|nr\.?)?\s*[:.]?\s*(?P<num>[A-Z0-9]{9,11})", F)
LABELED_ID_RE = re.compile(
    r"(?:Kunden|Personal|Mitarbeiter|Mitglieds|Vertrags|Versicherungs|Versicherten|Patienten|Mandanten|Matrikel|"
    r"Sozialversicherungs|Renten(?:versicherungs)?|SV|Ausweis|Pass|Führerschein|Fuehrerschein|Steuer-?ID|"
    r"Krankenversicherten|Policen|Fall|Akten|Schüler|Studenten|Bewerber|Benutzer|User|Login|Kennung)"
    r"[\s\-]*(?:nummer|nr\.?|no\.?|ID|kennung|zeichen|name)\s*[:.#]?\s*(?P<num>[A-Z0-9][A-Z0-9./\-]{2,24}[A-Z0-9])",
    F)
USER_PATH_RE = re.compile(r"(?:[\\/]|^)(?:Users|Benutzer|home|Dokumente und Einstellungen|Documents and Settings)"
                          r"[\\/](?P<user>[^\\/:*?\"<>|\s]{2,64})", F)

# ---------------------------------------------------------------- Geburtsdatum
MONTHS = (r"(?:Januar|Jänner|Februar|März|Maerz|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember|"
          r"Jan|Feb|Mär|Mrz|Apr|Jun|Jul|Aug|Sep|Sept|Okt|Nov|Dez)\.?")
DATE_RE = (rf"(?:\d{{1,2}}\.\s?\d{{1,2}}\.\s?(?:\d{{4}}|\d{{2}})|\d{{1,2}}\.\s?{MONTHS}\s+\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}}"
           rf"|\d{{1,2}}/\d{{1,2}}/\d{{2,4}})")
BIRTH_RE = re.compile(
    rf"(?:geb(?:oren)?\.?(?:\s+am)?|Geburtsdatum|Geb\.?-?\s?Datum|Geburtstag|Geburtsdat\.|DOB|Date of birth|"
    rf"born(?:\s+on)?|\*)\s*[:.]?\s*(?P<date>{DATE_RE})", F)

# ---------------------------------------------------------------- Anschrift
STREET_SUFFIX = (r"(?:stra(?:ß|ss)e|str\.|weg|allee|platz|gasse|ring|damm|ufer|chaussee|steig|pfad|markt|graben|"
                 r"berg|hof|park|garten|wall|zeile|kamp|feld|stieg|twiete|reihe|winkel|anger|höhe|hoehe|tor|brücke|"
                 r"bruecke|kai|promenade|passage|siedlung|aue|wiese|grund|heide|holz|wald|see|blick|tal)")
HOUSE_NO = r"\d{1,4}(?:\s?[a-zA-Z](?![a-zA-Z]))?(?:\s?[-/]\s?\d{1,4}(?:\s?[a-zA-Z](?![a-zA-Z]))?)?(?!\d|[.,]\d)"
STREET_RE = re.compile(
    rf"(?<![{UL}\-])(?:[A-ZÄÖÜ][{UL}.\-]*{STREET_SUFFIX}"
    rf"|(?:[A-ZÄÖÜ][{UL}\-]+[ \t]){{1,3}}(?:Stra(?:ß|ss)e|Str\.|Weg|Allee|Platz|Gasse|Ring|Damm|Ufer|Chaussee|Steig|"
    rf"Pfad|Markt|Graben|Hof|Park|Garten|Wall|Kamp|Feld|Stieg|Reihe|Winkel|Anger|Höhe|Tor|Kai|Promenade|Weg))"
    rf"[ \t]*,?[ \t]*{HOUSE_NO}")
STREET_PREFIX_RE = re.compile(
    rf"(?<![{UL}])(?:Am|An der|An den|An dem|Auf dem|Auf der|Auf den|Im|In der|In den|Zum|Zur|Unter den|Hinter der|"
    rf"Hinter dem|Vor dem|Vor der|Alte|Alter|Altes|Neue|Neuer|Neues|Kleine|Große|Lange)[ \t]+"
    rf"[A-ZÄÖÜ][{UL}\-]+(?:[ \t][A-ZÄÖÜ][{UL}\-]+)?[ \t]+\d{{1,3}}\s?[a-zA-Z]?(?![\d.,:])\b")
PLZ_CITY_RE = re.compile(
    rf"(?<![\d\w])(?:D-|DE-|A-|CH-)?(?P<plz>\d{{5}}|\d{{4}}(?=\s+[A-ZÄÖÜ]))[ \t]+(?P<city>[A-ZÄÖÜ][{UL}.]+"
    rf"(?:[ \t\-]+(?:an der|am|im|in der|bei|ob der|a\.\s?d\.|i\.\s?d\.|[A-ZÄÖÜ(][{UL}.()]+)){{0,3}})")
CITY_STOP = {"Euro", "EUR", "Stück", "Stk", "Mitarbeiter", "Einwohner", "Kunden", "Seiten", "Exemplare", "Personen",
             "Teilnehmer", "Punkte", "Tonnen", "Liter", "Meter", "Kilometer", "Stunden", "Minuten", "Tage", "Jahre",
             "Monate", "Wochen", "Dollar", "Franken", "Zeichen", "Mal", "Fälle", "Anträge", "Besucher", "Nutzer",
             "Einheiten", "Artikel", "Positionen", "Dateien", "Bytes", "Euro.", "Uhr"}
POSTFACH_RE = re.compile(r"\bPostfach\s+\d[\d ]{1,10}\d\b", F)


def _phone_ok(num: str, labeled: bool) -> bool:
    digits = re.sub(r"\D", "", num)
    if not 6 <= len(digits) <= 15:
        return False
    if DATE_LIKE_RE.match(num.strip()):
        return False
    if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{2,4}.*", num.strip()) and not labeled:
        return False
    if not labeled and len(digits) < 7:
        return False
    return True


def detect_structured(text: str) -> list[RawMatch]:
    out: list[RawMatch] = []
    add = out.append

    # E-Mail
    for m in EMAIL_RE.finditer(text):
        add(RawMatch(Category.EMAIL, m.start(), m.end(), 0.99, "email"))
    for m in EMAIL_OBF_RE.finditer(text):
        s, e = trim_span(text, m.start(), m.end())
        add(RawMatch(Category.EMAIL, s, e, 0.88, "email_obfuscated"))

    # IBAN
    for m in IBAN_RE.finditer(text):
        cc = m.group("cc").upper()
        length = IBAN_LENGTHS.get(cc)
        if not length:
            continue
        # genau "length" alphanumerische Zeichen ab Start übernehmen (keine Folgewörter verschlucken)
        count, end = 0, m.start()
        while end < len(text) and count < length:
            ch = text[end]
            if ch.isalnum():
                count += 1
            elif ch not in " \t":
                break
            end += 1
        if count != length:
            continue
        candidate = text[m.start():end]
        if end < len(text) and text[end].isalnum() and not text[end - 1] in " \t":
            continue  # IBAN geht weiter -> keine gültige Länge
        prefix = text[max(0, m.start() - 20):m.start()]
        if iban_valid(candidate):
            add(RawMatch(Category.BANK, m.start(), end, 0.99, "iban_checksum"))
        elif re.search(r"IBAN", prefix, F) or cc == "DE":
            add(RawMatch(Category.BANK, m.start(), end, 0.70 if "IBAN" in prefix.upper() else 0.55,
                         "iban_invalid_checksum"))

    # BIC
    for m in BIC_RE.finditer(text):
        bic = m.group("bic")
        if not bic_plausible(bic):
            continue
        before = text[max(0, m.start() - 25):m.start()]
        if BIC_LABEL_RE.search(before):
            conf = 0.97
        elif any(ch.isdigit() for ch in bic[6:]) or bic.endswith("XXX"):
            conf = 0.82
        else:
            conf = 0.50
        add(RawMatch(Category.BANK, m.start(), m.end(), conf, "bic"))

    # Kreditkarten
    for m in CARD_RE.finditer(text):
        num = m.group("num")
        if luhn_valid(num) and credit_card_brand(num):
            before = text[max(0, m.start() - 30):m.start()]
            conf = 0.98 if CARD_LABEL_RE.search(before) else 0.93
            add(RawMatch(Category.BANK, m.start("num"), m.end("num"), conf, "credit_card_luhn"))
    for rx, rule, conf in ((KONTO_RE, "account_number", 0.93), (BLZ_RE, "bank_code", 0.90)):
        for m in rx.finditer(text):
            s, e = trim_span(text, m.start("num"), m.end("num"))
            add(RawMatch(Category.BANK, s, e, conf, rule))

    # Telefon (bibliotheksgestützt)
    if phonenumbers is not None:
        try:
            for pm in PhoneNumberMatcher(text, "DE", leniency=Leniency.VALID):
                raw = pm.raw_string
                if not raw.lstrip().startswith(("+", "0", "(")):
                    continue
                prefix = text[max(0, pm.start - 30):pm.start]
                if NON_PHONE_CONTEXT.search(prefix):
                    continue
                if _phone_ok(raw, False):
                    add(RawMatch(Category.PHONE, pm.start, pm.end, 0.95, "phone_lib"))
        except Exception:
            pass
    for m in PHONE_LABELED_RE.finditer(text):
        num = m.group("num")
        s, e = trim_span(text, m.start("num"), m.end("num"), " \t-–./")
        label = m.group(0)[: m.start("num") - m.start()]
        single_letter = re.fullmatch(r"\s*[TFM]\.?\s*[:.]?\s*", label, F) is not None
        if single_letter and not re.fullmatch(r"\s*[TFM]\.?\s*:\s*", label, F):
            continue  # "T 123" ohne Doppelpunkt zu unsicher
        if _phone_ok(num, True):
            add(RawMatch(Category.PHONE, s, e, 0.90 if single_letter else 0.97, "phone_labeled"))
    for m in PHONE_GENERIC_RE.finditer(text):
        num = m.group("num")
        prefix = text[max(0, m.start() - 30):m.start()]
        if NON_PHONE_CONTEXT.search(prefix):
            continue
        if _phone_ok(num, False):
            s, e = trim_span(text, m.start("num"), m.end("num"), " \t-–./")
            digits = re.sub(r"\D", "", num)
            conf = 0.86 if num.startswith(("+", "00")) or len(digits) >= 9 else 0.72
            add(RawMatch(Category.PHONE, s, e, conf, "phone_pattern"))

    # Steuer-ID / Steuernummer / SVNR / Ausweis / Führerschein / sonstige
    for m in STEUER_ID_RE.finditer(text):
        num = m.group("num")
        if steuer_id_valid(num):
            before = text[max(0, m.start() - 45):m.start()]
            conf = 0.98 if re.search(STEUER_ID_LABEL, before, F) else 0.80
            add(RawMatch(Category.ID_NUMBER, m.start(), m.end(), conf, "tax_id_checksum"))
    for m in STEUERNUMMER_RE.finditer(text):
        add(RawMatch(Category.ID_NUMBER, m.start("num"), m.end("num"), 0.95, "tax_number"))
    for m in SVNR_RE.finditer(text):
        if svnr_valid(m.group("num")):
            add(RawMatch(Category.ID_NUMBER, m.start(), m.end(), 0.97, "social_security_checksum"))
    for m in ID_CARD_RE.finditer(text):
        num = m.group("num")
        if not any(c.isalpha() for c in num) and not ID_CARD_LABEL_RE.search(text[max(0, m.start() - 35):m.start()]):
            continue
        if id_card_valid(num):
            before = text[max(0, m.start() - 35):m.start()]
            conf = 0.97 if ID_CARD_LABEL_RE.search(before) else 0.75
            add(RawMatch(Category.ID_NUMBER, m.start(), m.end(), conf, "id_card_checksum"))
    for rx, rule, conf in ((KVNR_RE, "health_insurance_number", 0.95), (DRIVER_RE, "driver_license", 0.93)):
        for m in rx.finditer(text):
            add(RawMatch(Category.ID_NUMBER, m.start("num"), m.end("num"), conf, rule))
    for m in LABELED_ID_RE.finditer(text):
        num = m.group("num")
        if sum(ch.isdigit() for ch in num) < 2:
            continue
        s, e = trim_span(text, m.start("num"), m.end("num"), " .-/")
        add(RawMatch(Category.ID_NUMBER, s, e, 0.92, "labeled_identifier"))
    for m in USER_PATH_RE.finditer(text):
        user = m.group("user")
        if user.lower() in {"public", "default", "all users", "administrator", "admin", "shared"}:
            continue
        add(RawMatch(Category.NAME, m.start("user"), m.end("user"), 0.85, "username_in_path"))

    # Geburtsdatum
    for m in BIRTH_RE.finditer(text):
        label = m.group(0)[: m.start("date") - m.start()].strip()
        conf = 0.85 if label.startswith("*") else 0.97
        add(RawMatch(Category.BIRTHDATE, m.start("date"), m.end("date"), conf, "birthdate_labeled"))

    # Anschriften
    streets: list[tuple[int, int]] = []
    for rx, conf, rule in ((STREET_RE, 0.92, "street"), (STREET_PREFIX_RE, 0.75, "street_prefix")):
        for m in rx.finditer(text):
            s, e = trim_span(text, m.start(), m.end())
            if rule == "street_prefix" and re.search(r"\b(19|20)\d\d\b", text[s:e]):
                continue
            streets.append((s, e))
            add(RawMatch(Category.ADDRESS, s, e, conf, rule))
    for m in POSTFACH_RE.finditer(text):
        add(RawMatch(Category.ADDRESS, m.start(), m.end(), 0.85, "po_box"))
    for m in PLZ_CITY_RE.finditer(text):
        city_first = m.group("city").split()[0].rstrip(".,")
        if city_first in CITY_STOP:
            continue
        plz = m.group("plz")
        if len(plz) == 5 and not ("01001" <= plz <= "99998"):
            continue
        s, e = trim_span(text, m.start(), m.end())
        near_street = any(0 <= s - se <= 80 for _, se in streets)
        preceded_by_label = re.search(r"(?:Anschrift|Adresse|Wohnort|wohnhaft|PLZ|Ort)\s*[:.]?\s*$",
                                      text[max(0, s - 30):s], F)
        conf = 0.92 if near_street or preceded_by_label else (0.70 if len(plz) == 5 else 0.55)
        add(RawMatch(Category.ADDRESS, s, e, conf, "postal_code_city"))
    return out


# ---------------------------------------------------------------- Beschriftungs-/Spaltenkontext
LABEL_RULES: list[tuple[re.Pattern, Category, float]] = [
    (re.compile(r"^(?:vor-?\s?name|nach-?\s?name|familien-?\s?name|geburtsname|name|vor-\s?(?:und|&)\s?nachname|"
                r"vollst(?:ä|ae)ndiger\s+name|ansprechpartner(?:in)?|kontaktperson|kontakt|mitarbeiter(?:in)?|"
                r"kunde|kundin|kundenname|empf(?:ä|ae)nger(?:in)?|absender(?:in)?|sachbearbeiter(?:in)?|"
                r"bearbeiter(?:in)?|verantwortlich(?:e[rn]?)?|unterzeichner(?:in)?|inhaber(?:in)?|mieter(?:in)?|"
                r"vermieter(?:in)?|patient(?:in)?|antragsteller(?:in)?|teilnehmer(?:in)?|person|vertreter(?:in)?|"
                r"bewerber(?:in)?|sch(?:ü|ue)ler(?:in)?|student(?:in)?|autor(?:in)?|verfasser(?:in)?|"
                r"first\s?name|last\s?name|full\s?name|surname|given\s?name|contact(?:\s?person)?|employee|"
                r"owner|assignee|author)\b", F), Category.NAME, 0.92),
    (re.compile(r"^(?:tel(?:efon)?|telefonnummer|tel\.?-?nr|rufnummer|mobil(?:nummer|telefon)?|handy(?:nummer)?|"
                r"fax(?:nummer)?|telefax|phone|mobile|durchwahl)\b", F), Category.PHONE, 0.95),
    (re.compile(r"^(?:e-?mail(?:-?adresse)?|mail)\b", F), Category.EMAIL, 0.95),
    (re.compile(r"^(?:stra(?:ß|ss)e|str\.|hausnummer|haus-?nr|anschrift|adresse|wohnort|wohnanschrift|"
                r"privatanschrift|plz|postleitzahl|ort|stadt|wohnsitz|address|street|zip|city)\b", F),
     Category.ADDRESS, 0.88),
    (re.compile(r"^(?:geburtsdatum|geb\.?-?\s?datum|geburtstag|geboren(?:\s+am)?|date\s+of\s+birth|dob|birthday)\b", F),
     Category.BIRTHDATE, 0.95),
    (re.compile(r"^(?:kunden|personal|mitarbeiter|mitglieds|vertrags|versicherungs|versicherten|patienten|mandanten|"
                r"matrikel|sozialversicherungs|sv|renten(?:versicherungs)?|ausweis|pass|f(?:ü|ue)hrerschein|"
                r"krankenversicherten|steuer)[\s\-]*(?:nummer|nr\.?|id|no\.?)|^steuer-?id|^steuernummer|^idnr|"
                r"^personalausweis|^reisepass|^svnr|^employee\s?id|^customer\s?(?:id|no)", F),
     Category.ID_NUMBER, 0.92),
    (re.compile(r"^(?:iban|bic|swift|konto(?:nummer)?|kto|bankverbindung|blz|bankleitzahl|kreditkart(?:e|ennummer)|"
                r"kartennummer|account)\b", F), Category.BANK, 0.93),
]
EMPTYISH = re.compile(r"^[\s\-–—/.,:;_*#?xX0]*$|^(?:n/?a|k\.?\s?a\.?|keine?|none|null|ja|nein|true|false|-)$", F)


def label_category(label: str) -> tuple[Category, float] | None:
    label = (label or "").strip().rstrip(":").strip()
    if not label or len(label) > 60:
        return None
    for rx, cat, conf in LABEL_RULES:
        if rx.search(label):
            return cat, conf
    return None


def detect_by_labels(text: str, labels: Iterable[str]) -> list[RawMatch]:
    """Ganzer Zellinhalt als Fundstelle, wenn Spaltenüberschrift/Zeilenbeschriftung eindeutig ist."""
    out = []
    stripped = text.strip()
    if not stripped or len(stripped) > 160 or EMPTYISH.match(stripped) or set(stripped) <= {"█", " "}:
        return out
    for label in labels:
        res = label_category(label)
        if not res:
            continue
        cat, conf = res
        if cat == Category.PHONE and sum(ch.isdigit() for ch in stripped) < 5:
            continue
        if cat in (Category.ID_NUMBER, Category.BANK) and sum(ch.isdigit() for ch in stripped) < 2:
            continue
        if cat == Category.NAME and (any(ch.isdigit() for ch in stripped) or not any(ch.isalpha() for ch in stripped)):
            continue
        s, e = trim_span(text, 0, len(text), " \t\r\n")
        out.append(RawMatch(cat, s, e, conf, "column_label", "label"))
        break
    return out
