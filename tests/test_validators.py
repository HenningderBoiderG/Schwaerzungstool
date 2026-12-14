from schwaerzer.detection.validators import (bic_plausible, credit_card_brand, iban_valid, id_card_valid, luhn_valid,
                                             steuer_id_valid, svnr_valid)

import fixtures as fx


def test_iban():
    assert iban_valid("DE89 3704 0044 0532 0130 00")
    assert iban_valid("DE02120300000000202051")
    assert iban_valid("AT611904300234573201")
    assert iban_valid("CH9300762011623852957")
    assert not iban_valid("DE89 3704 0044 0532 0130 01")   # Prüfziffer falsch
    assert not iban_valid("DE89 3704 0044 0532 0130")      # Länge falsch
    assert not iban_valid("XX89370400440532013000")


def test_luhn_and_brand():
    assert luhn_valid("4111 1111 1111 1111") and credit_card_brand("4111111111111111") == "visa"
    assert luhn_valid("5555555555554444") and credit_card_brand("5555555555554444") == "mastercard"
    assert luhn_valid("378282246310005") and credit_card_brand("378282246310005") == "amex"
    assert not luhn_valid("4111 1111 1111 1112")


def test_steuer_id():
    assert steuer_id_valid(fx.STEUER_ID)
    wrong = fx.STEUER_ID[:-1] + str((int(fx.STEUER_ID[-1]) + 1) % 10)
    assert not steuer_id_valid(wrong)
    assert not steuer_id_valid("01234567890")


def test_svnr_and_idcard():
    assert svnr_valid(fx.SVNR)
    bad = fx.SVNR[:-1] + str((int(fx.SVNR[-1]) + 1) % 10)
    assert not svnr_valid(bad)
    assert id_card_valid(fx.IDCARD)
    assert not id_card_valid(fx.IDCARD[:-1] + str((int(fx.IDCARD[-1]) + 1) % 10))


def test_bic():
    assert bic_plausible("COBADEFFXXX") and bic_plausible("DEUTDEDB")
    assert not bic_plausible("ABCDXX12")
