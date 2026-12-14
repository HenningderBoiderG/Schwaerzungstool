"""Statuslogik, Qualitätskontrolle, Prüfbericht, KI-Anbindung, Fehlerbehandlung."""
import json
from types import SimpleNamespace

import pytest

import fixtures as fx
from schwaerzer.config import Config
from schwaerzer.models import Category, Decision, Status
from schwaerzer.pipeline import add_manual, analyze, redact, set_decisions, verify
from schwaerzer.report import build_report, to_html, to_json
from test_documents import SENSITIVE, leaks


# ------------------------------------------------------------------ Qualitätskontrolle: Negativkontrollen
def test_qc_rejects_unredacted_original(docx_bytes):
    """Wird das Original als 'Ergebnis' geprüft, MUSS die Kontrolle fehlschlagen."""
    an = analyze(docx_bytes, "brief.docx", Config())
    qc = verify(an, docx_bytes)
    assert not qc.passed and qc.known_value_hits > 0 and qc.residual_count > 0


def test_qc_rejects_unredacted_pdf(pdf_text_only):
    an = analyze(pdf_text_only, "brief.pdf", Config())
    qc = verify(an, pdf_text_only)
    assert not qc.passed


def test_qc_detects_value_left_elsewhere(xlsx_bytes):
    """Eine Fundstelle, die nicht angewendet werden kann, darf nie zu 'vollständig' führen."""
    an = analyze(xlsx_bytes, "kunden.xlsx", Config())
    # Simuliert einen Positionsfehler: die Fundstelle zeigt auf ein nicht existierendes Segment
    ib = [f for f in an.findings if f.category == Category.BANK]
    assert ib
    target = ib[0]
    an.findings = [f for f in an.findings if f is not target]
    import copy
    ghost = copy.copy(target)
    ghost.id = "ghost"
    ghost.location = copy.copy(target.location)
    ghost.location.segment_id = "does-not-exist"
    an.findings.append(ghost)
    res = redact(an)
    assert res.status == Status.INCOMPLETE
    assert res.qc.known_value_hits >= 1


# ------------------------------------------------------------------ Statuslogik / manuelle Kontrolle
def _uncertain_doc():
    from docx import Document
    import io
    d = Document()
    d.add_paragraph("Gestern hat Sabine angerufen und um Rückruf gebeten.")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def test_open_review_blocks_verified():
    an = analyze(_uncertain_doc(), "notiz.docx", Config())
    assert an.review_needed
    res = redact(an)
    assert res.status == Status.PARTIAL


def test_rejecting_uncertain_allows_verified():
    an = analyze(_uncertain_doc(), "notiz.docx", Config())
    set_decisions(an, {f.id: Decision.REJECTED for f in an.review_needed})
    res = redact(an)
    assert res.status == Status.VERIFIED


def test_approving_uncertain_redacts():
    an = analyze(_uncertain_doc(), "notiz.docx", Config())
    set_decisions(an, {f.id: Decision.APPROVED for f in an.review_needed})
    res = redact(an)
    assert res.status == Status.VERIFIED
    import io, zipfile
    assert "Sabine" not in zipfile.ZipFile(io.BytesIO(res.output_bytes)).read("word/document.xml").decode()


def test_user_can_reject_auto_finding_and_redact_twice(docx_bytes):
    an = analyze(docx_bytes, "brief.docx", Config())
    res1 = redact(an)
    keep = next(f for f in an.findings if f.category == Category.ADDRESS)
    set_decisions(an, {keep.id: Decision.REJECTED})
    res2 = redact(an)          # zweiter Lauf auf frischem Handler
    assert res1.output_bytes != res2.output_bytes
    # bewusst nicht geschwärzte Werte sind keine Restfunde
    assert res2.status == Status.VERIFIED, [i.code for i in res2.issues]
    assert keep.text.split()[0] in __import__("test_documents").all_zip_text(res2.output_bytes)


def test_manual_term(docx_bytes):
    an = analyze(docx_bytes, "brief.docx", Config())
    n = add_manual(an, "Vertrieb", Category.NAME)
    assert n >= 1
    res = redact(an)
    import io
    from docx import Document
    text = "\n".join(p.text for p in Document(io.BytesIO(res.output_bytes)).paragraphs)
    assert "Vertrieb" not in text


# ------------------------------------------------------------------ Bericht
def test_report_contains_no_personal_data(docx_bytes, xlsx_bytes, pdf_bytes):
    reports = []
    for data, name in [(docx_bytes, "Brief_an_Max_Mustermann.docx"), (xlsx_bytes, "kunden.xlsx"), (pdf_bytes, "b.pdf")]:
        an = analyze(data, name, Config())
        res = redact(an)
        rep = build_report(res)
        reports.append(rep)
        for key in ["dateiname", "dateiformat", "verarbeitungsdatum", "anzahl_erkannt", "anzahl_fundstellen_geschwaerzt",
                    "anzahl_unsichere_fundstellen_offen", "anzahl_nicht_vollstaendig_pruefbare_bereiche", "qualitaetskontrolle"]:
            assert key in rep
        assert set(rep["anzahl_erkannt"]) >= {"Telefonnummern", "E-Mail-Adressen", "Bankdaten", "Personennamen", "Anreden",
                                              "Weitere personenbezogene Daten"}
    blob = to_json(reports) + to_html(reports)
    assert leaks(blob, SENSITIVE + ["Max"]) == [], leaks(blob, SENSITIVE + ["Max"])
    assert "Brief_an_XXX_XXX" in blob or "Brief_an_XXX" in blob


# ------------------------------------------------------------------ Fehlerbehandlung
@pytest.mark.parametrize("data,name,code", [
    (b"hello", "x.txt", "unsupported"),
    (b"PK\x03\x04garbage", "x.docx", "corrupt"),
    (b"not a pdf", "x.pdf", "format_mismatch"),
    (b"%PDF-1.7 broken", "x.pdf", "corrupt"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100, "x.docx", "encrypted_or_legacy"),
])
def test_errors_never_report_success(data, name, code):
    an = analyze(data, name, Config())
    assert an.error_code == code
    res = redact(an)
    assert res.status == Status.FAILED and res.output_bytes is None


# ------------------------------------------------------------------ KI-Erkennung (Attrappe statt API)
class FakeClient:
    def __init__(self, payload, refusal=False):
        self.payload, self.refusal = payload, refusal
        self.sent = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.sent.append(kw)
        if self.refusal:
            return SimpleNamespace(stop_reason="refusal", content=[])
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps({"findings": self.payload}))])


def _doc(text):
    from docx import Document
    import io
    d = Document()
    for line in text.split("\n"):
        d.add_paragraph(line)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def test_llm_findings_anchored_and_hallucinations_discarded():
    data = _doc("Die Unterlagen hat Kowalczyk-Nguyen geprüft. Kontakt: a.b@example.org")
    cfg = Config()
    cfg.llm.enabled = True
    payload = [
        {"segment": 0, "text": "Kowalczyk-Nguyen", "category": "name", "confidence": 0.9},
        {"segment": 0, "text": "Hans Erfunden", "category": "name", "confidence": 0.99},   # steht nicht im Text
    ]
    client = FakeClient(payload)
    an = analyze(data, "x.docx", cfg, llm_client=client)
    names = {f.text for f in an.findings if f.category == Category.NAME}
    assert "Kowalczyk-Nguyen" in names and "Hans Erfunden" not in names
    assert an.llm_stats["discarded_not_found"] == 1
    sent = json.dumps([m["messages"] for m in client.sent], ensure_ascii=False)
    assert "a.b@example.org" not in sent and "[EMAIL]" in sent    # strukturierte Daten vorab maskiert
    assert client.sent[0]["model"] == "claude-opus-5-5"


def test_llm_failure_falls_back_to_local():
    cfg = Config()
    cfg.llm.enabled = True
    an = analyze(_doc("Sehr geehrter Herr Mustermann"), "x.docx", cfg, llm_client=FakeClient([], refusal=True))
    assert any(i.code == "llm_failed" for i in an.issues)
    assert any(f.category == Category.NAME for f in an.findings)


def test_llm_disabled_by_default_sends_nothing():
    client = FakeClient([])
    analyze(_doc("Sehr geehrter Herr Mustermann"), "x.docx", Config(), llm_client=client)
    assert client.sent == []


def test_cli_end_to_end(tmp_path, docx_bytes):
    from schwaerzer.cli import main
    src = tmp_path / "in"
    src.mkdir()
    (src / "a.docx").write_bytes(docx_bytes)
    code = main([str(src), "-o", str(tmp_path / "out")])
    assert code == 0
    assert (tmp_path / "out" / "a_geschwaerzt.docx").exists()
    assert (src / "a.docx").read_bytes() == docx_bytes
    rep = json.loads((tmp_path / "out" / "pruefbericht.json").read_text(encoding="utf-8"))
    assert rep["status"] == "verified"
