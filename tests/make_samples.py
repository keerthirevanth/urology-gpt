"""Make realistic sample files. The product is invented."""
from pathlib import Path


def make(folder: Path) -> None:
    import docx
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (BaseDocTemplate, Frame, NextPageTemplate, PageBreak, PageTemplate, Paragraph,
                                    Spacer, Table, TableStyle)
    from reportlab.pdfgen import canvas

    folder.mkdir(parents=True, exist_ok=True)
    st = getSampleStyleSheet()
    w, h = A4

    def furniture(c, d):
        c.setFont("Helvetica", 8)
        c.drawString(50, h - 30, "Samplolol Monograph CONFIDENTIAL")
        c.drawString(50, 25, f"Page {d.page} of 3")

    d = BaseDocTemplate(str(folder / "Samplolol_monograph.pdf"), pagesize=A4)
    one = Frame(50, 50, w - 100, h - 100)
    cols = [Frame(50, 50, w / 2 - 65, h - 100), Frame(w / 2 + 15, 50, w / 2 - 65, h - 100)]
    d.addPageTemplates([PageTemplate("one", [one], furniture), PageTemplate("two", cols, furniture)])
    table = Table([["Strength", "Pack size", "Shelf life"], ["4 mg", "30 tablets", "24 months"],
                   ["8 mg", "15 tablets", "18 months"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    left = " ".join(f"Left column sentence {i} describes the mechanism of samplolol." for i in range(45))
    d.build([
        Paragraph("Samplolol is an invented tablet used only to test this software.", st["Normal"]),
        Paragraph("\u2022 Take it after breakfast", st["Normal"]),
        Paragraph("\u2022 Do not crush the tablet", st["Normal"]), Spacer(1, 12), table,
        NextPageTemplate("two"), PageBreak(), Paragraph(left, st["Normal"]),
        Paragraph("Right column text says the washout period is 11 days.", st["Normal"]),
        NextPageTemplate("one"), PageBreak(),
        Paragraph("Samplolol must be stored below 25 degrees and away from light.", st["Normal"])])

    c = canvas.Canvas(str(folder / "scan.pdf"))
    c.rect(50, 50, 300, 300, fill=1)
    c.save()
    c = canvas.Canvas(str(folder / "locked.pdf"), encrypt="secret")
    c.drawString(50, 700, "Hidden text that needs a password to be read by anyone.")
    c.save()
    (folder / "broken.pdf").write_bytes(b"not a pdf")
    (folder / "old.doc").write_bytes(b"x")
    (folder / "~$temp.docx").write_bytes(b"x")

    w = docx.Document()
    w.add_heading("Stent guide", 0)
    w.add_heading("Sizes", 1)
    w.add_paragraph("The sample stent is an invented product for software testing")
    w.add_paragraph("Available in 6 Fr", style="List Bullet")
    t = w.add_table(rows=3, cols=3)
    for r, row in enumerate([["Code", "Length", "Coating"], ["ST-101", "26 cm", "hydrophilic"], ["ST-102", "28 cm", ""]]):
        for i, v in enumerate(row):
            t.cell(r, i).text = v
    w.add_heading("Insertion", 1)
    w.add_heading("Before the procedure", 2)
    w.add_paragraph("Check the pack seal before opening it.")
    w.save(folder / "Stent guide.docx")
