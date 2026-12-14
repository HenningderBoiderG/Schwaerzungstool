"""Prüfbericht (JSON/HTML). Enthält ausdrücklich KEINE Originalwerte – nur Zählungen, Kategorien,
Konfidenzen, Fundorte (Seite/Zelle/Bereich) und Prüfergebnisse."""
from __future__ import annotations

import html
import json
from collections import Counter

from . import __version__
from .models import CATEGORY_LABELS, Category, Decision, DocumentResult, Status

REPORT_COUNT_KEYS = [
    (Category.PHONE, "Telefonnummern"),
    (Category.EMAIL, "E-Mail-Adressen"),
    (Category.BANK, "Bankdaten"),
    (Category.NAME, "Personennamen"),
    (Category.SALUTATION, "Anreden"),
]
OTHER = (Category.ADDRESS, Category.BIRTHDATE, Category.ID_NUMBER)


def build_report(res: DocumentResult, thresholds=None) -> dict:
    found = Counter(f.category for f in res.findings)
    redacted = Counter(f.category for f in res.findings if f.will_redact)
    uncertain = [f for f in res.findings if f.decision == Decision.REVIEW]
    rejected = [f for f in res.findings if f.decision == Decision.REJECTED]
    qc = res.qc
    unverifiable = list(qc.unverifiable_areas) if qc else []
    counts = {label: found.get(cat, 0) for cat, label in REPORT_COUNT_KEYS}
    counts["Weitere personenbezogene Daten"] = sum(found.get(c, 0) for c in OTHER)
    return {
        "bericht": "Prüfbericht automatische Schwärzung",
        "software_version": __version__,
        "dateiname": res.filename,
        "ausgabedatei": res.output_filename,
        "dateiformat": res.file_format,
        "verarbeitungsdatum": res.processed_at,
        "status": res.status.value,
        "status_text": res.status.label,
        "fehler": res.error,
        "anzahl_erkannt": counts,
        "anzahl_erkannt_nach_kategorie": {CATEGORY_LABELS[c]: n for c, n in found.items()},
        "anzahl_geschwaerzt_nach_kategorie": {CATEGORY_LABELS[c]: n for c, n in redacted.items()},
        "anzahl_fundstellen_geschwaerzt": sum(redacted.values()),
        "anzahl_schwaerzungsbereiche": res.redacted_count,
        "anzahl_unsichere_fundstellen_offen": len(uncertain),
        "anzahl_abgelehnte_fundstellen": len(rejected),
        "anzahl_nicht_vollstaendig_pruefbare_bereiche": len(unverifiable),
        "nicht_vollstaendig_pruefbare_bereiche": unverifiable,
        "qualitaetskontrolle": None if qc is None else {
            "bestanden": qc.passed,
            "verbleibende_treffer_erneute_erkennung": qc.residual_count,
            "verbleibende_treffer_nach_kategorie": qc.residual_by_category,
            "vorkommen_urspruenglicher_werte": qc.known_value_hits,
            "pruefungen": qc.checks,
        },
        "hinweise": [i.as_dict() for i in res.issues],
        "fundstellen": [
            {
                "id": f.id,
                "kategorie": CATEGORY_LABELS[f.category],
                "konfidenz": round(f.confidence, 2),
                "verfahren": f.source,
                "regel": f.rule,
                "entscheidung": f.decision.value,
                "geschwaerzt": f.will_redact,
                "fundort": f.location.description,
                "seite": f.location.page,
                "zeichenlaenge": len(f.text),
            }
            for f in sorted(res.findings, key=lambda f: (f.location.page or 0, f.location.segment_id, f.location.start))
        ],
        "hinweis_datenschutz": "Dieser Bericht enthält keine Originalwerte der geschwärzten Angaben.",
    }


def to_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)


STATUS_COLORS = {
    Status.VERIFIED.value: "#1b7f3b",
    Status.PARTIAL.value: "#b26a00",
    Status.INCOMPLETE.value: "#b00020",
    Status.FAILED.value: "#b00020",
}


def to_html(reports: list[dict]) -> str:
    e = html.escape
    parts = ["""<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><title>Prüfbericht Schwärzung</title>
<style>body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:1000px;margin:2rem auto;color:#1d1d1f;padding:0 1rem}
h1{font-size:1.5rem}h2{font-size:1.2rem;margin-top:2rem;border-bottom:1px solid #ddd;padding-bottom:.3rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0;font-size:.9rem}td,th{border:1px solid #ddd;padding:.3rem .5rem;text-align:left}
th{background:#f4f4f6}.status{display:inline-block;padding:.2rem .6rem;border-radius:4px;color:#fff;font-weight:600}
.ok{color:#1b7f3b}.bad{color:#b00020}.small{color:#666;font-size:.85rem}</style></head><body>
<h1>Prüfbericht – automatische Schwärzung</h1>
<p class="small">Dieser Bericht enthält keine Originalwerte der geschwärzten Angaben.</p>"""]
    for r in reports:
        color = STATUS_COLORS.get(r["status"], "#555")
        parts.append(f"<h2>{e(r['dateiname'])}</h2>")
        parts.append(f"<p><span class='status' style='background:{color}'>{e(r['status_text'])}</span></p>")
        rows = [("Dateiformat", r["dateiformat"]), ("Verarbeitungsdatum", r["verarbeitungsdatum"]),
                ("Ausgabedatei", r.get("ausgabedatei") or "–")]
        if r.get("fehler"):
            rows.append(("Fehler", r["fehler"]))
        parts.append("<table>" + "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in rows) + "</table>")
        parts.append("<table><tr><th>Kategorie</th><th>erkannt</th></tr>" + "".join(
            f"<tr><td>{e(k)}</td><td>{v}</td></tr>" for k, v in r["anzahl_erkannt"].items()) + "</table>")
        summary = [("Tatsächlich geschwärzte Fundstellen", r["anzahl_fundstellen_geschwaerzt"]),
                   ("Schwärzungsbereiche (nach Zusammenführung)", r["anzahl_schwaerzungsbereiche"]),
                   ("Unsichere Fundstellen (offen)", r["anzahl_unsichere_fundstellen_offen"]),
                   ("Abgelehnte Fundstellen", r["anzahl_abgelehnte_fundstellen"]),
                   ("Nicht vollständig prüfbare Bereiche", r["anzahl_nicht_vollstaendig_pruefbare_bereiche"])]
        parts.append("<table>" + "".join(f"<tr><th>{e(k)}</th><td>{v}</td></tr>" for k, v in summary) + "</table>")
        if r["nicht_vollstaendig_pruefbare_bereiche"]:
            parts.append("<p><b>Nicht vollständig prüfbar:</b></p><ul>" + "".join(
                f"<li>{e(x)}</li>" for x in r["nicht_vollstaendig_pruefbare_bereiche"]) + "</ul>")
        qc = r.get("qualitaetskontrolle")
        if qc:
            verdict = "<span class='ok'>bestanden</span>" if qc["bestanden"] else "<span class='bad'>nicht bestanden</span>"
            parts.append(f"<p><b>Qualitätskontrolle:</b> {verdict}</p><table><tr><th>Prüfung</th><th>Ergebnis</th><th>Detail</th></tr>")
            for c in qc["pruefungen"]:
                if c.get("type") == "action":
                    parts.append(f"<tr><td>Maßnahme: {e(str(c.get('name')))}</td><td>durchgeführt</td>"
                                 f"<td>{e(str(c.get('count') or ''))}</td></tr>")
                else:
                    ok = "<span class='ok'>✔</span>" if c["passed"] else "<span class='bad'>✘</span>"
                    parts.append(f"<tr><td>{e(c['name'])}</td><td>{ok}</td><td>{e(str(c.get('detail', '')))}</td></tr>")
            parts.append("</table>")
        if r["hinweise"]:
            parts.append("<p><b>Hinweise:</b></p><ul>" + "".join(
                f"<li>[{e(i['severity'])}] {e(i['message'])}</li>" for i in r["hinweise"]) + "</ul>")
        if r["fundstellen"]:
            parts.append("<details><summary>Fundstellen (ohne Inhalte)</summary><table><tr><th>Kategorie</th><th>Fundort</th>"
                         "<th>Konfidenz</th><th>Verfahren</th><th>Entscheidung</th></tr>")
            for f in r["fundstellen"]:
                parts.append(f"<tr><td>{e(f['kategorie'])}</td><td>{e(f['fundort'])}</td><td>{f['konfidenz']:.2f}</td>"
                             f"<td>{e(f['verfahren'])}</td><td>{e(f['entscheidung'])}</td></tr>")
            parts.append("</table></details>")
    parts.append("</body></html>")
    return "".join(parts)
