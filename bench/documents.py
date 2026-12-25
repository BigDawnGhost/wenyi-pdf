"""Tagged PDFs that are public, and which of their pages are measured.

Their tags say what is a paragraph, a cell or a running head, so nobody has to label them.
``DEVELOPMENT`` was used to find and mend rules. ``SEALED`` was opened once, on 2026-12-25, with the
rules of commit df28dc0; since then it is development material too. Collect new documents, and do
not look at them, before the next claim about unseen ones.
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pypdfium2 as pdfium

NIST = "https://nvlpubs.nist.gov/nistpubs/"
GOV_UK = "https://assets.publishing.service.gov.uk/media/"
DEVELOPMENT = {
    "treasury": GOV_UK + "695bdb56a2fb6c15f98d19a2/25-26_Sustainability_Reporting_Guidance.pdf",
    "fips": NIST + "FIPS/NIST.FIPS.180-4.pdf",
    "ecb": "https://www.ecb.europa.eu/pub/pdf/ecbu/eb202401.en.pdf",
    "epa": "https://www.epa.gov/system/files/documents/2022-04/"
    "us-ghg-inventory-2022-chapter-executive-summary.pdf",
    "irs501": "https://www.irs.gov/pub/irs-pdf/p501.pdf",
    "jp": "https://www.boj.or.jp/mopo/outlook/gor2401b.pdf",
    "nist800207": NIST + "SpecialPublications/NIST.SP.800-207.pdf",
    "nistir": NIST + "ir/2022/NIST.IR.8286C.pdf",
    "usgs": "https://pubs.usgs.gov/periodicals/mcs2024/mcs2024.pdf",
    "usgs2": "https://pubs.usgs.gov/fs/2020/3044/fs20203044.pdf",
}
SEALED = {
    "bea": "https://www.bea.gov/sites/default/files/2024-03/gdp4q23-3rd.pdf",
    "cswp": NIST + "CSWP/NIST.CSWP.29.pdf",
    "ecbfsr": "https://www.ecb.europa.eu/pub/pdf/fsr/ecb.fsr202405~7f212449c8.en.pdf",
    "epa2": "https://www.epa.gov/sites/default/files/2021-04/documents/"
    "us-ghg-inventory-2021-main-text.pdf",
    "irs15": "https://www.irs.gov/pub/irs-pdf/p15.pdf",
    "irsi": "https://www.irs.gov/pub/irs-pdf/iw9.pdf",
    "medicare": "https://www.medicare.gov/Pubs/pdf/10050-medicare-and-you.pdf",
    "nces": "https://nces.ed.gov/pubs2023/2023144.pdf",
    "sir": "https://pubs.usgs.gov/sir/2020/5001/sir20205001.pdf",
    "sp80053": NIST + "SpecialPublications/NIST.SP.800-53r5.pdf",
    "uscis": "https://www.uscis.gov/sites/default/files/document/guides/M-654.pdf",
}
WORK = Path(__file__).resolve().parent.parent / "work" / "bench"


def names(chosen: list[str]) -> list[str]:
    """Documents by name; "development" and "sealed" stand for all of a set."""
    sets = {"development": list(DEVELOPMENT), "sealed": list(SEALED)}
    return [name for item in chosen for name in sets.get(item, [item])]


def path_of(name: str) -> Path:
    path = WORK / "pdf" / f"{name}.pdf"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(
            {**DEVELOPMENT, **SEALED}[name], headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(request, timeout=60) as answer:
            path.write_bytes(answer.read())
    return path


def pages_of(name: str, count: int = 12) -> list[int]:
    """Twelve pages spread evenly over the document, counted from zero."""
    document = pdfium.PdfDocument(path_of(name))
    last = len(document) - 1
    document.close()
    return sorted({round(step * last / (count - 1)) for step in range(count)})
