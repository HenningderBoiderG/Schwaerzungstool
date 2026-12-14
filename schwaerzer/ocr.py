"""OCR mit Tesseract: Text mit Zeichenpositionen für bildbasierte Inhalte."""
from __future__ import annotations

import io
import logging
import shutil
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

from PIL import Image, ImageDraw

log = logging.getLogger(__name__)

Box = tuple[float, float, float, float]


@dataclass
class OCRResult:
    text: str = ""
    char_boxes: list[Optional[Box]] = field(default_factory=list)  # pro Zeichen; None = Trennzeichen
    word_count: int = 0
    mean_conf: float = 0.0
    low_conf_ratio: float = 0.0
    width: int = 0
    height: int = 0

    @property
    def quality_ok(self) -> bool:
        """Heuristik: OCR-Ergebnis gilt als belastbar, wenn kaum unsichere Wörter vorkommen."""
        if self.word_count == 0:
            return True
        return self.mean_conf >= 60 and self.low_conf_ratio <= 0.2

    def boxes_for_span(self, start: int, end: int) -> list[Box]:
        """Fasst Zeichenboxen einer Spanne zeilenweise zusammen."""
        rects: list[list[float]] = []
        for b in self.char_boxes[start:end]:
            if b is None:
                continue
            if rects and abs(rects[-1][1] - b[1]) < (b[3] - b[1]) * 0.6 and b[0] >= rects[-1][0] - 2:
                r = rects[-1]
                r[0], r[1], r[2], r[3] = min(r[0], b[0]), min(r[1], b[1]), max(r[2], b[2]), max(r[3], b[3])
            else:
                rects.append(list(b))
        return [tuple(r) for r in rects]  # type: ignore[misc]


@lru_cache(maxsize=1)
def tesseract_available() -> bool:
    try:
        import pytesseract  # noqa: F401
    except Exception:
        return False
    if not shutil.which("tesseract"):
        return False
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


@lru_cache(maxsize=4)
def _available_langs() -> tuple[str, ...]:
    try:
        import pytesseract
        return tuple(pytesseract.get_languages(config=""))
    except Exception:
        return ()


def _lang(requested: str) -> str:
    langs = _available_langs()
    parts = [p for p in requested.split("+") if not langs or p in langs]
    return "+".join(parts) or "eng"


def ocr_image(img: Image.Image, language: str = "deu+eng", min_conf: int = 30) -> OCRResult:
    import pytesseract
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    data = pytesseract.image_to_data(img, lang=_lang(language), config="--psm 3",
                                     output_type=pytesseract.Output.DICT)
    res = OCRResult(width=img.width, height=img.height)
    parts: list[str] = []
    boxes: list[Optional[Box]] = []
    confs: list[float] = []
    last_key = None
    n = len(data["text"])
    for i in range(n):
        word = (data["text"][i] or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if not word:
            continue
        confs.append(conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        if last_key is not None:
            sep = " " if key == last_key else "\n"
            parts.append(sep)
            boxes.append(None)
        last_key = key
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        # Wortbox gleichmäßig auf Zeichen verteilen
        cw = w / max(1, len(word))
        for k, ch in enumerate(word):
            parts.append(ch)
            boxes.append((x + k * cw, y, x + (k + 1) * cw, y + h))
    res.text = "".join(parts)
    res.char_boxes = boxes
    res.word_count = len(confs)
    if confs:
        valid = [c for c in confs if c >= 0]
        res.mean_conf = sum(valid) / len(valid) if valid else 0.0
        res.low_conf_ratio = sum(1 for c in confs if 0 <= c < min_conf) / len(confs)
    return res


def redact_image_bytes(data: bytes, boxes: list[Box], pad: int = 3) -> tuple[bytes, str]:
    """Schwärzt Bildbereiche pixelgenau (Pixel werden überschrieben) und kodiert neu.
    Metadaten (EXIF etc.) werden dabei nicht übernommen."""
    img = Image.open(io.BytesIO(data))
    fmt = (img.format or "PNG").upper()
    if img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    fill = 0 if img.mode == "L" else ((0, 0, 0, 255) if img.mode == "RGBA" else (0, 0, 0))
    for x0, y0, x1, y1 in boxes:
        draw.rectangle([x0 - pad, y0 - pad, x1 + pad, y1 + pad], fill=fill)
    out = io.BytesIO()
    save_fmt = fmt if fmt in ("PNG", "JPEG", "GIF", "BMP", "TIFF") else "PNG"
    if save_fmt == "JPEG":
        img = img.convert("RGB")
        img.save(out, format="JPEG", quality=92)
    elif save_fmt == "GIF":
        img.convert("RGB").save(out, format="GIF")
    else:
        img.save(out, format=save_fmt)
    return out.getvalue(), save_fmt


def strip_image_metadata(data: bytes) -> Optional[bytes]:
    """Bild ohne EXIF/XMP neu kodieren (Kamera-, GPS-, Autorinformationen)."""
    try:
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "").upper()
        if fmt not in ("JPEG", "PNG", "TIFF"):
            return None
        if fmt == "JPEG" and not img.info.get("exif") and "xmp" not in img.info and "icc_profile" not in img.info:
            return None
        if fmt == "PNG" and not any(k in img.info for k in ("exif", "XML:com.adobe.xmp", "Author", "Comment",
                                                            "Description", "Title", "Software")):
            return None
        out = io.BytesIO()
        clean = Image.new(img.mode, img.size)
        clean.putdata(list(img.getdata()))
        if fmt == "JPEG":
            clean.save(out, format="JPEG", quality=95)
        else:
            if img.mode == "P" and img.getpalette():
                clean.putpalette(img.getpalette())
            clean.save(out, format=fmt)
        return out.getvalue()
    except Exception:
        return None


def placeholder_image(data: bytes) -> tuple[bytes, str]:
    """Neutrale graue Fläche in Originalgröße (wenn Bildinhalte nicht prüfbar sind)."""
    try:
        img = Image.open(io.BytesIO(data))
        size, fmt = img.size, (img.format or "PNG").upper()
    except Exception:
        size, fmt = (10, 10), "PNG"
    ph = Image.new("RGB", size, (200, 200, 200))
    out = io.BytesIO()
    save_fmt = fmt if fmt in ("PNG", "JPEG", "GIF", "BMP", "TIFF") else "PNG"
    ph.save(out, format=save_fmt)
    return out.getvalue(), save_fmt
