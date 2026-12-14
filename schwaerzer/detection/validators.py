"""Prüfziffern- und Formatvalidierungen (IBAN, Luhn, Steuer-ID, SVNR, Ausweis, BIC)."""
from __future__ import annotations

import re

IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BR": 29, "BY": 28,
    "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18,
    "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28, "IE": 22,
    "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20, "LB": 28, "LC": 32, "LI": 21, "LT": 20,
    "LU": 20, "LV": 21, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15,
    "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24, "SC": 31, "SE": 24, "SI": 19,
    "SK": 24, "SM": 27, "ST": 25, "SV": 28, "TL": 23, "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}

ISO_COUNTRIES = set("""AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV
BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR
GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG
KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX
MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG
SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG
VI VN VU WF WS XK YE YT ZA ZM ZW""".split())


def iban_valid(iban: str) -> bool:
    s = re.sub(r"\s+", "", iban).upper()
    if len(s) < 15 or not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", s):
        return False
    expected = IBAN_LENGTHS.get(s[:2])
    if expected is None or len(s) != expected:
        return False
    rearranged = s[4:] + s[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


def luhn_valid(number: str) -> bool:
    digits = [int(d) for d in re.sub(r"\D", "", number)]
    if len(digits) < 12:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def credit_card_brand(number: str) -> str | None:
    d = re.sub(r"\D", "", number)
    n = len(d)
    if d.startswith("4") and n in (13, 16, 19):
        return "visa"
    if n == 16 and (51 <= int(d[:2]) <= 55 or 2221 <= int(d[:4]) <= 2720):
        return "mastercard"
    if n == 15 and d[:2] in ("34", "37"):
        return "amex"
    if n in (16, 19) and (d.startswith("6011") or d.startswith("65") or 644 <= int(d[:3]) <= 649):
        return "discover"
    if n in (16, 19) and 3528 <= int(d[:4]) <= 3589:
        return "jcb"
    if n == 14 and (d[:2] in ("36", "38") or 300 <= int(d[:3]) <= 305):
        return "diners"
    if 16 <= n <= 19 and d[:2] in ("50", "56", "57", "58", "67", "63"):
        return "maestro"
    return None


def steuer_id_valid(number: str) -> bool:
    """Steuerliche Identifikationsnummer (11 Ziffern, ISO 7064 MOD 11,10)."""
    d = re.sub(r"\D", "", number)
    if len(d) != 11 or d[0] == "0":
        return False
    first10 = d[:10]
    counts = [first10.count(c) for c in set(first10)]
    # genau eine Ziffer kommt 2- oder 3-mal vor, die übrigen höchstens einmal
    if not (sorted(counts, reverse=True)[0] in (2, 3) and sum(1 for c in counts if c > 1) == 1):
        return False
    product = 10
    for ch in first10:
        s = (int(ch) + product) % 10
        if s == 0:
            s = 10
        product = (s * 2) % 11
    check = 11 - product
    if check == 10:
        check = 0
    return check == int(d[10])


def svnr_valid(number: str) -> bool:
    """Deutsche Sozialversicherungs-/Rentenversicherungsnummer: 2 Ziffern Bereich,
    6 Ziffern Geburtsdatum (TTMMJJ), Anfangsbuchstabe Geburtsname, 2 Ziffern Seriennummer, Prüfziffer."""
    s = re.sub(r"\s+", "", number).upper()
    m = re.fullmatch(r"(\d{2})(\d{2})(\d{2})(\d{2})([A-Z])(\d{2})(\d)", s)
    if not m:
        return False
    day, month = int(m.group(2)), int(m.group(3))
    if not (1 <= day <= 31 or 41 <= day <= 71) or not 1 <= month <= 12:  # Tag +40 bei Mehrfachvergabe
        return False
    letter = ord(m.group(5)) - 64
    digits = m.group(1) + m.group(2) + m.group(3) + m.group(4) + f"{letter:02d}" + m.group(6)
    weights = [2, 1, 2, 5, 7, 1, 2, 1, 2, 1, 2, 1]
    total = 0
    for dch, w in zip(digits, weights):
        p = int(dch) * w
        total += p // 10 + p % 10
    return total % 10 == int(m.group(7))


def svnr_check_digit(prefix11: str) -> int:
    """Hilfsfunktion (Tests): Prüfziffer zu den ersten 11 Zeichen."""
    m = re.fullmatch(r"(\d{8})([A-Z])(\d{2})", prefix11.upper())
    assert m
    digits = m.group(1) + f"{ord(m.group(2)) - 64:02d}" + m.group(3)
    weights = [2, 1, 2, 5, 7, 1, 2, 1, 2, 1, 2, 1]
    total = 0
    for dch, w in zip(digits, weights):
        p = int(dch) * w
        total += p // 10 + p % 10
    return total % 10


def icao_check_digit(value: str) -> int:
    total = 0
    weights = (7, 3, 1)
    for i, ch in enumerate(value.upper()):
        if ch.isdigit():
            v = int(ch)
        elif ch.isalpha():
            v = ord(ch) - 55
        else:
            v = 0
        total += v * weights[i % 3]
    return total % 10


def id_card_valid(value: str) -> bool:
    """Deutsche Personalausweis-/Passnummer (9 Zeichen + Prüfziffer)."""
    s = value.upper().replace(" ", "")
    if not re.fullmatch(r"[CFGHJKLMNPRTVWXYZ0-9]{9}\d", s):
        return False
    return icao_check_digit(s[:9]) == int(s[9])


def bic_plausible(bic: str) -> bool:
    s = bic.upper()
    return bool(re.fullmatch(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?", s)) and s[4:6] in ISO_COUNTRIES
