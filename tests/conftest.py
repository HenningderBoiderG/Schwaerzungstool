import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

import fixtures as fx  # noqa: E402
from schwaerzer.config import Config  # noqa: E402
from schwaerzer.ocr import tesseract_available  # noqa: E402

needs_ocr = pytest.mark.skipif(not tesseract_available(), reason="Tesseract nicht installiert")


@pytest.fixture
def cfg():
    return Config()


@pytest.fixture(scope="session")
def docx_bytes():
    return fx.make_docx()


@pytest.fixture(scope="session")
def xlsx_bytes():
    return fx.make_xlsx()


@pytest.fixture(scope="session")
def pdf_bytes():
    return fx.make_pdf(scanned_page=True)


@pytest.fixture(scope="session")
def pdf_text_only():
    return fx.make_pdf(scanned_page=False)
