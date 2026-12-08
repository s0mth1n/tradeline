"""PDFs into the plain text the suite reads, with page markers so sources still point at a page.

Digital PDFs: pdftotext -layout (poppler) keeps table columns as text columns.
Scanned PDFs: pdftotext finds no words, so each page is rendered (pdftoppm) and read by OCR (tesseract).
Both tools must be installed; nothing is uploaded anywhere. A page that OCR cannot read is kept as a marker
so a person knows something is missing instead of it vanishing quietly."""
import shutil
import subprocess
import tempfile
import os


def _have(cmd):
    return shutil.which(cmd) is not None


def _pdftotext(path):
    out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, timeout=120)
    if out.returncode != 0:
        raise ValueError(f"pdftotext failed: {out.stderr.decode('utf-8', 'replace')[:200]}")
    return out.stdout.decode("utf-8", "replace")


def _ocr_page(png):
    out = subprocess.run(["tesseract", png, "stdout", "--psm", "6"], capture_output=True, timeout=180)
    if out.returncode != 0:
        return ""
    return out.stdout.decode("utf-8", "replace")


def text_from_pdf(path):
    """Full text of a PDF with '---- page N ----' markers between pages, the marker style Doc already reads."""
    if not _have("pdftotext"):
        raise ValueError("pdftotext (poppler) is not installed")
    raw = _pdftotext(path)
    pages = raw.split("\f")
    words = sum(len(p.split()) for p in pages)
    if words >= max(10, len(pages) * 3):  # a digital PDF: text is embedded
        return "".join(f"---- page {i} ----\n{p}\n" for i, p in enumerate(pages, 1) if p.strip())
    if not (_have("pdftoppm") and _have("tesseract")):
        raise ValueError("no embedded text (a scanned PDF) and pdftoppm or tesseract is not installed for OCR")
    with tempfile.TemporaryDirectory() as d:
        base = os.path.join(d, "pg")
        out = subprocess.run(["pdftoppm", "-r", "200", "-png", path, base], capture_output=True, timeout=600)
        if out.returncode != 0:
            raise ValueError(f"pdftoppm failed: {out.stderr.decode('utf-8', 'replace')[:200]}")
        pngs = sorted(f for f in os.listdir(d) if f.startswith("pg") and f.endswith(".png"))
        if not pngs:
            raise ValueError("no pages could be rendered from this PDF")
        parts = []
        for i, f in enumerate(pngs, 1):
            text = _ocr_page(os.path.join(d, f)).strip()
            parts.append(f"---- page {i} ----\n{text if text else '[OCR could not read this page: a person reads it]'}\n")
        return "".join(parts)


def main():
    import sys
    if len(sys.argv) != 2:
        print("usage: python -m tradeline.pdf FILE.pdf > doc.txt", file=sys.stderr)
        sys.exit(2)
    sys.stdout.write(text_from_pdf(sys.argv[1]))


if __name__ == "__main__":
    main()
