"""Creates markers.pdf: one ArUco marker (DICT_4X4_50) per A4 page, printed at its real size.

    pip install reportlab
    python make_markers.py

Print at 100% / "Actual size" (NOT "Fit to page"), then measure the black square:
it must be exactly the size written under it (150 mm by default).
"""
import cv2
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

import config

dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
W, H = A4
pdf = canvas.Canvas("markers.pdf", pagesize=A4)

for mid, (key, name, size_mm) in config.MARKERS.items():
    cells = cv2.aruco.generateImageMarker(dictionary, mid, 6)   # 4x4 bits + 1-cell black border
    size = size_mm * mm
    cell = size / 6
    x0 = (W - size) / 2
    y0 = (H - size) / 2 + 20 * mm

    # white quiet zone + thin cut guide
    pdf.setStrokeColorRGB(0.75, 0.75, 0.75)
    pdf.setDash(3, 3)
    pdf.rect(x0 - 15 * mm, y0 - 15 * mm, size + 30 * mm, size + 30 * mm, stroke=1, fill=0)
    pdf.setDash()

    pdf.setFillColorRGB(0, 0, 0)
    for r in range(6):
        for c in range(6):
            if cells[r, c] < 128:
                pdf.rect(x0 + c * cell, y0 + (5 - r) * cell, cell + 0.2, cell + 0.2, stroke=0, fill=1)

    pdf.setFont("Helvetica-Bold", 30)
    pdf.drawCentredString(W / 2, y0 - 32 * mm, name)
    pdf.setFont("Helvetica", 13)
    pdf.drawCentredString(W / 2, y0 - 41 * mm, f"ArUco ID {mid}  ·  DICT_4X4_50  ·  black square = {size_mm} mm")
    pdf.setFont("Helvetica", 10)
    pdf.drawCentredString(W / 2, 15 * mm, "Print at 100% (Actual size). Keep the white border around the marker.")
    pdf.showPage()

pdf.save()
print("markers.pdf created")
