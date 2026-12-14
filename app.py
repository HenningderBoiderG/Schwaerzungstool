"""Streamlit-Oberfläche: streamlit run app.py"""
from __future__ import annotations

import io
import os
import zipfile

import pandas as pd
import streamlit as st

from schwaerzer import __version__
from schwaerzer.config import Config
from schwaerzer.models import CATEGORY_LABELS, Category, Decision, Status
from schwaerzer.ocr import tesseract_available
from schwaerzer.pipeline import add_manual, analyze, redact
from schwaerzer.report import build_report, to_html, to_json

st.set_page_config(page_title="Schwärzer – automatische Schwärzung", page_icon="⬛", layout="wide")

STATUS_STYLE = {
    Status.VERIFIED: ("✅", "success"),
    Status.PARTIAL: ("⚠️", "warning"),
    Status.INCOMPLETE: ("❌", "error"),
    Status.FAILED: ("❌", "error"),
}
DECISION_LABEL = {Decision.AUTO: "automatisch", Decision.REVIEW: "unsicher – prüfen", Decision.APPROVED: "bestätigt",
                  Decision.REJECTED: "abgelehnt"}

ss = st.session_state
ss.setdefault("analyses", {})   # key -> Analysis
ss.setdefault("results", {})    # key -> DocumentResult
ss.setdefault("upload_key", 0)


# ----------------------------------------------------------------------------- Einstellungen
def sidebar_config() -> Config:
    cfg = Config()
    st.sidebar.header("Schwärzungskategorien")
    for cat in Category:
        cfg.categories[cat.value] = st.sidebar.checkbox(CATEGORY_LABELS[cat], value=True, key=f"cat_{cat.value}")
    st.sidebar.header("Erkennungssicherheit")
    cfg.thresholds.auto = st.sidebar.slider("Automatisch schwärzen ab Konfidenz", 0.5, 1.0, 0.80, 0.01,
                                            help="Treffer darunter erscheinen als 'unsicher' zur manuellen Prüfung.")
    cfg.thresholds.minimum = st.sidebar.slider("Treffer ignorieren unter", 0.0, 0.8, 0.40, 0.05)
    with st.sidebar.expander("OCR (Scans und Bilder)"):
        ok = tesseract_available()
        st.caption("Tesseract: " + ("verfügbar ✅" if ok else "nicht installiert ❌ – Bildinhalte gelten als nicht prüfbar"))
        cfg.ocr.mode = st.radio("OCR-Modus", ["auto", "always", "off"], index=0,
                                format_func={"auto": "Automatisch (Scans + Bilder)", "always": "Jede PDF-Seite",
                                             "off": "Aus"}.get)
    with st.sidebar.expander("Datenschutz & Ausgabe"):
        p = cfg.privacy
        p.replacement_style = st.radio("Ersetzung", ["block", "label"],
                                       format_func={"block": "████ (Layout bleibt erhalten)",
                                                    "label": "[GESCHWÄRZT]"}.get)
        p.scrub_metadata = st.checkbox("Metadaten/Autoren entfernen", True)
        p.accept_tracked_changes = st.checkbox("Änderungsverfolgung bereinigen (gelöschten Text entfernen)", True)
        p.remove_comments = st.checkbox("Kommentare vollständig entfernen (statt schwärzen)", False)
        p.remove_embedded_files = st.checkbox("Eingebettete Dateien/Objekte entfernen", True)
        p.replace_embedded_images = st.checkbox("Alle Bilder in Word/Excel durch Platzhalter ersetzen", False)
        p.salutation_include_greeting = st.checkbox("Grußformel ('Sehr geehrter') mitschwärzen", True)
    with st.sidebar.expander("KI-Erkennung (optional, extern)"):
        st.caption("Standardmäßig aus. Wenn aktiviert, werden Textausschnitte (ohne Dateien; strukturierte Daten "
                   "vorab maskiert) an die Claude API gesendet. Zugangsdaten: `ant auth login` oder ANTHROPIC_API_KEY.")
        cfg.llm.enabled = st.checkbox("Claude API verwenden", False)
        cfg.llm.model = st.text_input("Modell", cfg.llm.model)
    with st.sidebar.expander("Eigene Begriffe"):
        terms = st.text_area("Immer schwärzen (ein Begriff pro Zeile)", "")
        allow = st.text_area("Nie schwärzen (z. B. eigener Firmenname)", "")
        cfg.custom_terms = [t.strip() for t in terms.splitlines() if t.strip()]
        cfg.allow_list = [t.strip() for t in allow.splitlines() if t.strip()]
    st.sidebar.caption(f"Version {__version__} · Verarbeitung lokal im Arbeitsspeicher")
    return cfg


def context_snippet(an, f, width=45) -> str:
    text = an.segment_text(f.location.segment_id)
    s, e = f.location.start, f.location.end
    left = text[max(0, s - width):s].replace("\n", " ⏎ ")
    right = text[e:e + width].replace("\n", " ⏎ ")
    return f"…{left}【{text[s:e]}】{right}…"


def findings_frame(an) -> pd.DataFrame:
    rows = []
    for f in sorted(an.findings, key=lambda f: (f.decision != Decision.REVIEW, f.location.page or 0,
                                                f.location.segment_id, f.location.start)):
        rows.append({
            "id": f.id,
            "Schwärzen": f.will_redact,
            "Kategorie": CATEGORY_LABELS[f.category],
            "Text": f.text,
            "Konfidenz": round(f.confidence, 2),
            "Status": DECISION_LABEL[f.decision],
            "Fundort": f.location.description,
            "Kontext": context_snippet(an, f),
            "Verfahren": f.source,
        })
    return pd.DataFrame(rows)


def apply_editor(an, df: pd.DataFrame) -> None:
    """Haken gesetzt -> schwärzen; Haken entfernt -> abgelehnt. Unsichere Treffer ohne Haken bleiben offen,
    bis sie bestätigt oder (Button) abgelehnt werden – offene Treffer verhindern den Status 'vollständig geprüft'."""
    wanted = dict(zip(df["id"], df["Schwärzen"]))
    for f in an.findings:
        if f.id not in wanted:
            continue
        v = bool(wanted[f.id])
        if v and not f.will_redact:
            f.decision = Decision.APPROVED
        elif not v and f.will_redact:
            f.decision = Decision.REJECTED


# ----------------------------------------------------------------------------- Hauptbereich
cfg = sidebar_config()
st.title("⬛ Schwärzer")
st.caption("Automatische Erkennung und irreversible Schwärzung personenbezogener Daten in PDF, Word und Excel. "
           "Originaldateien werden nicht verändert.")

uploads = st.file_uploader("Dokumente hochladen (PDF, DOCX, XLSX)", type=["pdf", "docx", "xlsx"],
                           accept_multiple_files=True, key=f"up_{ss.upload_key}")
c1, c3 = st.columns([1, 1])
start = c1.button("1 · Analysieren", type="primary", disabled=not uploads)
if c3.button("Sitzung leeren (alle Daten verwerfen)"):
    ss.analyses, ss.results = {}, {}
    ss.upload_key += 1
    st.rerun()

if start and uploads:
    ss.analyses, ss.results = {}, {}
    bar = st.progress(0.0, text="Analyse läuft …")
    for i, up in enumerate(uploads):
        bar.progress(i / len(uploads), text=f"Analysiere {i + 1}/{len(uploads)} …")
        key = f"{i}:{up.name}"
        ss.analyses[key] = analyze(up.getvalue(), up.name, cfg)
    bar.progress(1.0, text="Analyse abgeschlossen")

for key, an in list(ss.analyses.items()):
    with st.expander(f"📄 {an.filename}", expanded=True):
        if an.error:
            st.error(f"Verarbeitung nicht möglich: {an.error}")
            continue
        n_auto = sum(1 for f in an.findings if f.decision == Decision.AUTO)
        n_rev = sum(1 for f in an.findings if f.decision == Decision.REVIEW)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Fundstellen", len(an.findings))
        m2.metric("automatisch", n_auto)
        m3.metric("unsicher – bitte prüfen", n_rev)
        m4.metric("Textbereiche", len(an.segments))
        for iss in an.issues:
            (st.warning if iss.severity in ("warning", "error") else st.info)(iss.message)
        if n_rev:
            b1, b2, _ = st.columns([1, 1, 3])
            if b1.button("Alle unsicheren schwärzen", key=f"accall_{key}"):
                for f in an.findings:
                    if f.decision == Decision.REVIEW:
                        f.decision = Decision.APPROVED
                st.rerun()
            if b2.button("Alle unsicheren ablehnen", key=f"rejall_{key}"):
                for f in an.findings:
                    if f.decision == Decision.REVIEW:
                        f.decision = Decision.REJECTED
                st.rerun()
        if an.findings:
            df = findings_frame(an)
            edited = st.data_editor(
                df, key=f"ed_{key}", hide_index=True, use_container_width=True,
                column_config={"id": None, "Schwärzen": st.column_config.CheckboxColumn(help="Haken = wird geschwärzt"),
                               "Konfidenz": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")},
                disabled=["Kategorie", "Text", "Konfidenz", "Status", "Fundort", "Kontext", "Verfahren"])
            apply_editor(an, edited)
        else:
            st.info("Keine personenbezogenen Daten erkannt.")
        with st.form(f"manual_{key}", clear_on_submit=True):
            mc1, mc2, mc3 = st.columns([3, 2, 1])
            term = mc1.text_input("Zusätzlichen Begriff schwärzen (alle Vorkommen)")
            cat = mc2.selectbox("Kategorie", list(Category), format_func=lambda c: CATEGORY_LABELS[c])
            if mc3.form_submit_button("Hinzufügen") and term:
                n = add_manual(an, term, cat)
                st.success(f"{n} Vorkommen hinzugefügt.") if n else st.warning("Begriff nicht gefunden.")
                ss.analyses[key] = an

redact_btn = False
if ss.analyses:
    st.divider()
    redact_btn = st.button("2 · Schwärzen und prüfen", type="primary",
                           help="Schwärzt alle markierten Fundstellen und führt die Qualitätskontrolle durch.")
if redact_btn:
    bar = st.progress(0.0, text="Schwärzung und Qualitätskontrolle …")
    items = list(ss.analyses.items())
    for i, (key, an) in enumerate(items):
        bar.progress(i / len(items), text=f"Schwärze und prüfe {i + 1}/{len(items)} …")
        ss.results[key] = redact(an)
    bar.progress(1.0, text="Fertig")

if ss.results:
    st.header("Ergebnisse")
    reports = []
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        for key, res in ss.results.items():
            rep = build_report(res)
            reports.append(rep)
            icon, kind = STATUS_STYLE[res.status]
            st.subheader(f"{icon} {res.filename}")
            getattr(st, kind)(res.status.label + (f" – {res.error}" if res.error else ""))
            if res.status == Status.PARTIAL:
                st.caption("Die Datei wurde geschwärzt, aber nicht alle Bereiche konnten vollständig geprüft werden "
                           "(siehe Bericht). Bitte manuell kontrollieren.")
            if res.status == Status.INCOMPLETE:
                st.caption("Die Qualitätskontrolle hat verbliebene Inhalte gefunden. Datei NICHT ohne Nacharbeit weitergeben.")
            if res.qc:
                k1, k2, k3, k4 = st.columns(4)
                k1.metric("geschwärzte Fundstellen", rep["anzahl_fundstellen_geschwaerzt"])
                k2.metric("Restfunde (Prüfung)", res.qc.residual_count + res.qc.known_value_hits)
                k3.metric("offen/unsicher", rep["anzahl_unsichere_fundstellen_offen"])
                k4.metric("nicht prüfbar", rep["anzahl_nicht_vollstaendig_pruefbare_bereiche"])
                checks = [c for c in res.qc.checks if c.get("type") != "action"]
                st.dataframe(pd.DataFrame([{"Prüfung": c["name"], "bestanden": "✔" if c["passed"] else "✘",
                                            "Detail": c.get("detail", "")} for c in checks]),
                             hide_index=True, use_container_width=True)
            if res.output_bytes:
                d1, d2 = st.columns(2)
                d1.download_button("⬇ Geschwärzte Datei", res.output_bytes, file_name=res.output_filename,
                                   key=f"dl_{key}")
                d2.download_button("⬇ Prüfbericht (JSON)", to_json(rep), file_name=f"{res.output_filename}.bericht.json",
                                   key=f"dlr_{key}")
                zf.writestr(res.output_filename, res.output_bytes)
                with st.expander("Vorschau des Ergebnisses"):
                    if res.file_format == "PDF":
                        import pymupdf
                        doc = pymupdf.open(stream=res.output_bytes, filetype="pdf")
                        for pno in range(min(doc.page_count, 5)):
                            st.image(doc[pno].get_pixmap(dpi=80).tobytes("png"), caption=f"Seite {pno + 1}")
                    else:
                        from schwaerzer.pipeline import HANDLERS
                        h = HANDLERS["." + res.file_format.lower()](res.output_bytes, Config())
                        h.cfg.ocr.mode = "off"
                        for seg in h.segments()[:300]:
                            if seg.text.strip() and not seg.location.area.startswith("Dokumenteigenschaften"):
                                st.text(f"[{seg.location.description}] {seg.text[:500]}")
        zf.writestr("pruefbericht.json", to_json(reports))
        zf.writestr("pruefbericht.html", to_html(reports))
    st.download_button("⬇ Alles als ZIP (Dateien + Prüfberichte)", zbuf.getvalue(), file_name="geschwaerzt.zip",
                       type="primary")
    st.download_button("⬇ Prüfbericht (HTML)", to_html(reports), file_name="pruefbericht.html")
