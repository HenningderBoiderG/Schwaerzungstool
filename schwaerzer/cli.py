"""Kommandozeile: python -m schwaerzer DATEI|ORDNER … -o AUSGABEORDNER"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import Config
from .models import Category, Status
from .pipeline import SUPPORTED, process
from .report import build_report, to_html, to_json

EXIT = {Status.VERIFIED: 0, Status.PARTIAL: 2, Status.INCOMPLETE: 3, Status.FAILED: 4}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="schwaerzer", description="Automatische, irreversible Schwärzung "
                                 "personenbezogener Daten in PDF, DOCX und XLSX.")
    ap.add_argument("inputs", nargs="+", help="Dateien oder Ordner")
    ap.add_argument("-o", "--output", required=True, help="Ausgabeordner (Originale werden nie verändert)")
    ap.add_argument("-c", "--config", help="Konfigurationsdatei (JSON)")
    ap.add_argument("--categories", help="Kommagetrennt: " + ",".join(c.value for c in Category))
    ap.add_argument("--auto-threshold", type=float, help="Schwelle für automatische Schwärzung (0–1)")
    ap.add_argument("--redact-uncertain", action="store_true", help="auch unsichere Treffer schwärzen")
    ap.add_argument("--ocr", choices=["auto", "always", "off"], help="OCR-Modus")
    ap.add_argument("--llm", action="store_true", help="KI-Erkennung (Claude API) zusätzlich verwenden")
    ap.add_argument("--term", action="append", default=[], help="zusätzlicher Begriff, der immer geschwärzt wird")
    ap.add_argument("--allow", action="append", default=[], help="Begriff, der nie geschwärzt wird")
    ap.add_argument("--style", choices=["block", "label"], help="Ersetzungsstil")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")

    cfg = Config.load(args.config)
    if args.categories:
        wanted = {c.strip() for c in args.categories.split(",")}
        cfg.categories = {c.value: c.value in wanted for c in Category}
    if args.auto_threshold is not None:
        cfg.thresholds.auto = args.auto_threshold
    if args.redact_uncertain:
        cfg.redact_uncertain = True
    if args.ocr:
        cfg.ocr.mode = args.ocr
    if args.llm:
        cfg.llm.enabled = True
    if args.style:
        cfg.privacy.replacement_style = args.style
    cfg.custom_terms += args.term
    cfg.allow_list += args.allow

    files: list[Path] = []
    for inp in args.inputs:
        p = Path(inp)
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.suffix.lower() in SUPPORTED)
        elif p.is_file():
            files.append(p)
        else:
            print(f"Nicht gefunden: {inp}", file=sys.stderr)
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    reports, worst = [], Status.VERIFIED
    order = [Status.VERIFIED, Status.PARTIAL, Status.INCOMPLETE, Status.FAILED]
    for f in files:
        data = f.read_bytes()
        an, res = process(data, f.name, cfg)
        if res.output_bytes:
            target = out_dir / res.output_filename
            if target.resolve() == f.resolve():
                raise SystemExit("Ausgabe würde Original überschreiben – abgebrochen.")
            target.write_bytes(res.output_bytes)
        rep = build_report(res)
        reports.append(rep)
        open_review = len(an.review_needed)
        print(f"{f.name}: {res.status.label} | geschwärzt: {rep['anzahl_fundstellen_geschwaerzt']} | "
              f"unsicher (nicht geschwärzt): {open_review}" + (f" | Fehler: {res.error}" if res.error else ""))
        if order.index(res.status) > order.index(worst):
            worst = res.status
    if reports:
        (out_dir / "pruefbericht.json").write_text(to_json(reports if len(reports) > 1 else reports[0]), encoding="utf-8")
        (out_dir / "pruefbericht.html").write_text(to_html(reports), encoding="utf-8")
    return EXIT[worst] if files else 1


if __name__ == "__main__":
    sys.exit(main())
