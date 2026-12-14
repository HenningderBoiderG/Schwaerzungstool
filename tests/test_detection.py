"""Erkennung auf Textebene (deutsche Geschäftskorrespondenz). Nur synthetische Daten."""
import pytest

from schwaerzer.config import Config
from schwaerzer.detection.engine import DetectionEngine
from schwaerzer.models import Category, Decision, Location, Segment

import fixtures as fx


def detect(text, cfg=None, context=None):
    seg = Segment("s", text, Location("s", 0, 0), context=context or {})
    return DetectionEngine(cfg or Config()).detect([seg], use_llm=False)


def texts(findings, cat=None, auto_only=True):
    return {f.text for f in findings if (cat is None or f.category == cat) and (not auto_only or f.will_redact)}


# ------------------------------------------------------------------ Telefon
@pytest.mark.parametrize("num", [
    "0171 1234567", "0171/1234567", "+49 171 1234567", "+49 (0)30 12345678", "0049 30 12345678", "(030) 123 456 78",
    "030-12345678", "089/12 34 56-0", "+43 1 5321234", "+41 44 668 18 00", "+33 1 42 68 53 00", "+1 212 555 0100",
])
def test_phone_formats(num):
    f = detect(f"Bitte rufen Sie mich unter {num} an.")
    assert any(num.strip() in x or x in num for x in texts(f, Category.PHONE)), texts(f)


@pytest.mark.parametrize("text,num", [("Tel.: 0711 5556667", "0711 5556667"), ("Fax 040 7654321", "040 7654321"),
                                      ("Mobil: 0151-22334455", "0151-22334455"), ("Durchwahl: -2345 (Zentrale 0221 99000)", "0221 99000")])
def test_phone_labeled(text, num):
    assert num in texts(detect(text), Category.PHONE)


@pytest.mark.parametrize("text", ["Rechnungsnummer 2024-00123 vom 12.03.2024", "Bestellnummer: 0123456789",
                                  "Am 12.03.2024 um 14:30 Uhr", "Summe 1.234.567,89 EUR", "Version 10.2.3.4"])
def test_phone_no_false_positive(text):
    assert not texts(detect(text), Category.PHONE)


# ------------------------------------------------------------------ E-Mail
@pytest.mark.parametrize("mail", ["max.mustermann@beispiel-gmbh.de", "erika+news@example.org", "m.müller@bücher.de",
                                  "info@sub.domain.example.co.uk", "A.B_C-D@Example.COM"])
def test_email(mail):
    assert mail in texts(detect(f"Kontakt: {mail}, danke."), Category.EMAIL)


def test_email_obfuscated():
    assert texts(detect("Schreiben Sie an max (at) example (dot) de"), Category.EMAIL)


# ------------------------------------------------------------------ Bank
def test_iban_bic_card():
    f = detect(f"IBAN: {fx.IBAN} BIC: COBADEFFXXX, Karte {fx.CARD}, Konto-Nr. 1234567890, BLZ 370 400 44")
    bank = texts(f, Category.BANK)
    assert fx.IBAN in bank and "COBADEFFXXX" in bank and fx.CARD in bank
    assert "1234567890" in bank and "370 400 44" in bank
    assert not texts(f, Category.PHONE), "Telefon-Treffer innerhalb der IBAN muss verworfen werden"


def test_invalid_iban_is_uncertain():
    f = detect("IBAN: DE89 3704 0044 0532 0130 01")
    assert all(not x.will_redact for x in f if x.category == Category.BANK)
    assert any(x.category == Category.BANK and x.decision == Decision.REVIEW for x in f)


# ------------------------------------------------------------------ Anreden und Namen
@pytest.mark.parametrize("text,salut,name", [
    ("Herr Max Mustermann hat angerufen.", "Herr Max Mustermann", "Max Mustermann"),
    ("Frau Erika Mustermann", "Frau Erika Mustermann", "Erika Mustermann"),
    ("Wir schreiben Herrn Max Mustermann.", "Herrn Max Mustermann", "Max Mustermann"),
    ("Frau Dr. Erika Mustermann", "Frau Dr. Erika Mustermann", "Erika Mustermann"),
    ("Herrn Dr. Max Mustermann", "Herrn Dr. Max Mustermann", "Max Mustermann"),
    ("Sehr geehrter Herr Mustermann,", "Sehr geehrter Herr Mustermann", "Mustermann"),
    ("Sehr geehrte Frau Mustermann,", "Sehr geehrte Frau Mustermann", "Mustermann"),
    ("Sehr geehrte Frau Dr. Mustermann,", "Sehr geehrte Frau Dr. Mustermann", "Mustermann"),
    ("Sehr geehrter Herr Dr. Mustermann,", "Sehr geehrter Herr Dr. Mustermann", "Mustermann"),
    ("An Herrn Max Mustermann", "An Herrn Max Mustermann", "Max Mustermann"),
    ("An Frau Erika Mustermann", "An Frau Erika Mustermann", "Erika Mustermann"),
    ("Sehr geehrter Herr Prof. Dr. med. Weißhaupt", "Sehr geehrter Herr Prof. Dr. med. Weißhaupt", "Weißhaupt"),
    ("z. Hd. Frau Dipl.-Ing. Anna Schulze-Wendt", "z. Hd. Frau Dipl.-Ing. Anna Schulze-Wendt", "Anna Schulze-Wendt"),
    ("Hr. Özdemir meldet sich.", "Hr. Özdemir", "Özdemir"),
    ("Herrn/Frau Lindqvist", "Herrn/Frau Lindqvist", "Lindqvist"),
])
def test_salutations(text, salut, name):
    f = detect(text)
    assert salut in texts(f, Category.SALUTATION), texts(f)
    assert name in texts(f, Category.NAME), texts(f)


@pytest.mark.parametrize("text,name", [
    ("Sehr geehrter Herr Müller", "Müller"),
    ("Wir bitten Frau Schneider um Rückmeldung.", "Schneider"),
    ("Der Ansprechpartner, Herr Dr. Schmidt, ist erreichbar unter 030 1234567.", "Schmidt"),
    ("Mit freundlichen Grüßen, Thomas Becker", "Thomas Becker"),
    ("Mit freundlichen Grüßen\n\nThomas Becker\nVertrieb", "Thomas Becker"),
    ("Viele Grüße\nJörgen Abelsen", "Jörgen Abelsen"),
    ("i. A. Sabine Krämer-Lohmann", "Sabine Krämer-Lohmann"),
    ("Ansprechpartner: Kai-Uwe Brökelmann", "Kai-Uwe Brökelmann"),
    ("Geschäftsführer: Dr. Klaus Beispiel", "Klaus Beispiel"),
    ("Erika Mustermann, geb. Gablerová", "Gablerová"),
    ("Teilnehmer: Mustermann, Erika", "Mustermann, Erika"),
    ("Hans-Peter von Weizsäcker übernimmt.", "Hans-Peter von Weizsäcker"),
    ("ANNA SCHMIDT", "ANNA SCHMIDT"),
    ("Herrn\nDr. Max Mustermann\nMusterstraße 1", "Max Mustermann"),
])
def test_names_in_context(text, name):
    assert name in texts(detect(text), Category.NAME), texts(detect(text), auto_only=False)


def test_multiline_name():
    f = detect("Herrn\nMax\nMustermann")
    assert "Max\nMustermann" in texts(f, Category.NAME)


def test_name_variants_ae_oe_ue_propagation():
    segs = [Segment("a", "Sehr geehrter Herr Müller,", Location("a", 0, 0)),
            Segment("b", "Die Akte MUELLER und Herrn Muellers Antrag sowie Müllers Rückfrage.", Location("b", 0, 0))]
    f = DetectionEngine(Config()).detect(segs, use_llm=False)
    names_b = {x.text for x in f if x.location.segment_id == "b" and x.category == Category.NAME and x.will_redact}
    assert "Muellers" in names_b and "Müllers" in names_b


def test_propagation_of_surname_and_email():
    segs = [Segment("a", "Ansprechpartnerin ist Frau Dr. Petra Lindenau.", Location("a", 0, 0)),
            Segment("b", "Lindenau hat zugestimmt; Kopie an petra.l@example.org", Location("b", 0, 0)),
            Segment("c", "Rückfragen: petra.l@example.org", Location("c", 0, 0))]
    f = DetectionEngine(Config()).detect(segs, use_llm=False)
    assert any(x.location.segment_id == "b" and x.text == "Lindenau" and x.will_redact for x in f)
    assert any(x.location.segment_id == "c" and x.category == Category.EMAIL for x in f)


@pytest.mark.parametrize("text", [
    "Sehr geehrte Damen und Herren,", "Die Frau des Kunden hat angerufen.", "Wir danken für Ihre Anfrage vom 3. Mai.",
    "Die Beispiel GmbH liefert im August.", "Herzliche Grüße aus Berlin", "Rechnung Nr. 4711 über 200 Euro",
])
def test_no_false_positive_names(text):
    assert not texts(detect(text), Category.NAME), texts(detect(text))


def test_firstname_alone_is_uncertain():
    f = detect("Gestern hat Sabine angerufen.")
    names = [x for x in f if x.category == Category.NAME]
    assert names and all(x.decision == Decision.REVIEW for x in names)


# ------------------------------------------------------------------ Weitere Daten
def test_other_identifiers():
    f = detect(f"Steuer-ID: {fx.STEUER_ID}; SV-Nr. {fx.SVNR}; Personalausweisnummer {fx.IDCARD}; "
               "Kundennummer: KD-2024-77815; Personalnummer 004711; Steuernummer 21/815/08150; geb. am 12.03.1980")
    ids = texts(f, Category.ID_NUMBER)
    assert fx.STEUER_ID in ids and fx.SVNR in ids and fx.IDCARD in ids
    assert "KD-2024-77815" in ids and "004711" in ids and "21/815/08150" in ids
    assert "12.03.1980" in texts(f, Category.BIRTHDATE)


def test_addresses():
    f = detect("Anschrift: Musterstraße 12a, 10115 Berlin; Postfach 12 34 56; Am Alten Markt 3")
    addr = texts(f, Category.ADDRESS, auto_only=False)
    assert "Musterstraße 12a" in addr and "10115 Berlin" in addr and "Postfach 12 34 56" in addr
    assert "Am Alten Markt 3" in addr


def test_column_labels():
    f = detect("Jörgen", context={"labels": ["Vorname"]})
    assert "Jörgen" in texts(f, Category.NAME)
    f = detect("4917198765432", context={"labels": ["Telefon"]})
    assert texts(f, Category.PHONE)


def test_category_toggle():
    cfg = Config()
    cfg.categories["phone"] = False
    f = detect("Herr Max Mustermann, Tel. 0171 1234567", cfg)
    assert not texts(f, Category.PHONE) and texts(f, Category.NAME)


def test_thresholds_configurable():
    cfg = Config()
    cfg.thresholds.auto = 0.99
    f = detect("Sehr geehrter Herr Müller", cfg)
    assert all(x.decision == Decision.REVIEW for x in f)


def test_allow_list_and_custom_terms():
    cfg = Config()
    cfg.allow_list = ["Thomas Becker"]
    cfg.custom_terms = ["Projekt Falkenhorst"]
    f = detect("Mit freundlichen Grüßen\nThomas Becker\nProjekt Falkenhorst", cfg)
    assert "Thomas Becker" not in texts(f) and "Projekt Falkenhorst" in texts(f)


def test_finding_repr_masks_value():
    f = detect("Herr Max Mustermann")
    assert all("Mustermann" not in repr(x) for x in f)
