"""Tagged PDFs that are public, and which of their pages are measured.

Their tags say what is a paragraph, a cell or a running head, so nobody has to label them.
``DEVELOPMENT`` was used to find and mend rules. ``SEALED`` was opened once, on 2026-12-25, with the
rules of commit df28dc0, ``REVIEW`` on 2026-12-26 with those of commit d91baff, to see what each rule
is worth, and ``CONTROL`` on the same day, to see what the changes made after that did to documents
nobody had looked at. By now all of them are development material. Collect new documents, and do not
look at them, before the next claim about unseen ones.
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
REVIEW = {
    "bmwk": "https://www.bmwk.de/Redaktion/DE/Publikationen/Wirtschaft/"
    "jahreswirtschaftsbericht-2024.pdf?__blob=publicationFile",
    "boe_es": "https://www.boe.es/boe/dias/2018/12/06/pdfs/BOE-A-2018-16673.pdf",
    "cisa": "https://www.cisa.gov/sites/default/files/2023-10/SecureByDesign_1025_508c.pdf",
    "cisa2": "https://www.cisa.gov/sites/default/files/2023-04/"
    "zero_trust_maturity_model_v2_508.pdf",
    "constitucion": "https://www.boe.es/buscar/pdf/1978/BOE-A-1978-31229-consolidado.pdf",
    "destatis": "https://www.destatis.de/DE/Themen/Querschnitt/Jahrbuch/"
    "statistisches-jahrbuch-2019-dl.pdf?__blob=publicationFile",
    "ecb_de": "https://www.ecb.europa.eu/pub/pdf/annrep/ecb.ar2023~d033c21ac2.de.pdf",
    "ecb_fr": "https://www.ecb.europa.eu/pub/pdf/annrep/ecb.ar2023~d033c21ac2.fr.pdf",
    "ema_de": "https://www.ema.europa.eu/de/documents/product-information/"
    "comirnaty-epar-product-information_de.pdf",
    "grundgesetz": "https://www.gesetze-im-internet.de/englisch_gg/englisch_gg.pdf",
    "ipcc": "https://www.ipcc.ch/report/ar6/syr/downloads/report/IPCC_AR6_SYR_SPM.pdf",
    "irs17": "https://www.irs.gov/pub/irs-pdf/p17.pdf",
    "irs_es": "https://www.irs.gov/pub/irs-pdf/p17sp.pdf",
    "jres": NIST + "jres/126/jres.126.036.pdf",
    "jres4": NIST + "jres/124/jres.124.015.pdf",
    "nasa": "https://www.nasa.gov/wp-content/uploads/2018/09/"
    "nasa_systems_engineering_handbook_0.pdf",
    "nice": "https://www.nice.org.uk/guidance/ng136/resources/"
    "hypertension-in-adults-diagnosis-and-management-pdf-66141722710213",
    "ntsb": "https://www.ntsb.gov/investigations/AccidentReports/Reports/AIR2401.pdf",
    "sp80038g": NIST + "SpecialPublications/NIST.SP.800-38G.pdf",
    "sp80090b": NIST + "SpecialPublications/NIST.SP.800-90B.pdf",
    "tn2106": NIST + "TechnicalNotes/NIST.TN.2106.pdf",
    "usgs_circ": "https://pubs.usgs.gov/circ/1441/circ1441.pdf",
    "usgs_ofr": "https://pubs.usgs.gov/of/2020/1033/ofr20201033.pdf",
    "usgs_tm": "https://pubs.usgs.gov/tm/04/a03/tm4a3.pdf",
}
CONTROL = {
    "boe2": "https://www.boe.es/boe/dias/2015/10/02/pdfs/BOE-A-2015-10565.pdf",
    "eb2403": "https://www.ecb.europa.eu/pub/pdf/ecbu/eb202403.en.pdf",
    "epa3": "https://www.epa.gov/system/files/documents/2024-04/"
    "us-ghg-inventory-2024-chapter-3-energy.pdf",
    "i1040": "https://www.irs.gov/pub/irs-pdf/i1040gi.pdf",
    "ipcc2": "https://www.ipcc.ch/report/ar6/wg1/downloads/report/IPCC_AR6_WGI_SPM.pdf",
    "ir8259a": NIST + "ir/2020/NIST.IR.8259A.pdf",
    "jres126b": NIST + "jres/126/jres.126.013.pdf",
    "nces2": "https://nces.ed.gov/pubs2022/2022144.pdf",
    "nice2": "https://www.nice.org.uk/guidance/ng28/resources/"
    "type-2-diabetes-in-adults-management-pdf-1837338615493",
    "ntsb3": "https://www.ntsb.gov/investigations/AccidentReports/Reports/MIR2401.pdf",
    "p463": "https://www.irs.gov/pub/irs-pdf/p463.pdf",
    "p596sp": "https://www.irs.gov/pub/irs-pdf/p596sp.pdf",
    "pp1842": "https://pubs.usgs.gov/pp/1842/a/pp1842a.pdf",
    "sir21": "https://pubs.usgs.gov/sir/2021/5044/sir20215044.pdf",
    "sir22": "https://pubs.usgs.gov/sir/2022/5010/sir20225010.pdf",
    "sp1500": NIST + "SpecialPublications/NIST.SP.1500-1r2.pdf",
    "sp80063b": NIST + "SpecialPublications/NIST.SP.800-63b.pdf",
    "tm6": "https://pubs.usgs.gov/tm/06/a55/tm6a55.pdf",
    "tn1900": NIST + "TechnicalNotes/NIST.TN.1900.pdf",
}
SETS = {"development": DEVELOPMENT, "sealed": SEALED, "review": REVIEW, "control": CONTROL}
WORK = Path(__file__).resolve().parent.parent / "work" / "bench"


def names(chosen: list[str]) -> list[str]:
    """Documents by name; "development", "sealed", "review" and "control" stand for a whole set."""
    return [name for item in chosen for name in SETS.get(item, [item])]


def path_of(name: str) -> Path:
    path = WORK / "pdf" / f"{name}.pdf"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        address = next(documents[name] for documents in SETS.values() if name in documents)
        request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=60) as answer:
            path.write_bytes(answer.read())
    return path


def pages_of(name: str, count: int = 12) -> list[int]:
    """Twelve pages spread evenly over the document, counted from zero."""
    document = pdfium.PdfDocument(path_of(name))
    last = len(document) - 1
    document.close()
    return sorted({round(step * last / (count - 1)) for step in range(count)})
