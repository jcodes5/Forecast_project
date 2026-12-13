#!/usr/bin/env python3
"""Build a printable Word draft of the ForecastFusion research project."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DOCS = PROJECT_ROOT / "docs"
ASSETS = DOCS / "assets"
CASE = PROJECT_ROOT / "data" / "case_studies" / "20250909"
VERIFICATION = CASE / "verification" / "verification.json"
POINTS = CASE / "verification" / "points.csv"

TOWN_COLORS = {"Observed": "#1f4e79", "GFS": "#c58b12", "ECMWF": "#0f8f6c"}


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def add_page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(text)
    run._r.append(fld_end)


def add_toc(document: Document) -> None:
    paragraph = document.add_paragraph()
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = ' TOC \\o "1-3" \\h \\z \\u '
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "Right-click and choose Update Field to build the table of contents."
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(text)
    run._r.append(fld_end)


def add_body(document: Document, text: str, bold_lead: str | None = None) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    paragraph.paragraph_format.first_line_indent = Cm(1.0)
    paragraph.paragraph_format.space_after = Pt(6)
    if bold_lead:
        lead = paragraph.add_run(bold_lead)
        lead.bold = True
    paragraph.add_run(text)


def add_bullets(document: Document, items: list[str]) -> None:
    for item in items:
        paragraph = document.add_paragraph(style="List Bullet")
        paragraph.paragraph_format.space_after = Pt(2)
        paragraph.add_run(item)


def add_table(document: Document, headers: list[str], rows: list[list[str]], caption: str) -> None:
    cap = document.add_paragraph(caption, style="Caption")
    cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    header_cells = table.rows[0].cells
    for index, header in enumerate(headers):
        header_cells[index].text = header
        set_cell_shading(header_cells[index], "D9E2F3")
        for paragraph in header_cells[index].paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in paragraph.runs:
                run.bold = True
                run.font.size = Pt(9)
    for row in rows:
        cells = table.add_row().cells
        for index, value in enumerate(row):
            cells[index].text = value
            for paragraph in cells[index].paragraphs:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in paragraph.runs:
                    run.font.size = Pt(9)
    document.add_paragraph()


def add_figure(document: Document, path: Path, caption: str, width: float = 6.2) -> None:
    document.add_picture(str(path), width=Inches(width))
    document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap = document.add_paragraph(caption, style="Caption")
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER


def add_equation(document: Document, equation: str, number: str | None = None) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(4)
    text = equation if number is None else f"{equation}    ({number})"
    run = paragraph.add_run(text)
    run.font.name = "Cambria Math"
    run.font.size = Pt(11)


def make_town_figure(points: list[dict], path: Path) -> None:
    towns = [row["town"] for row in points]
    observed = [float(row["observed_mm"]) for row in points]
    gfs = [float(row["gfs_mm"]) for row in points]
    ecmwf = [float(row["ecmwf_mm"]) for row in points]
    x = range(len(towns))
    width = 0.26
    fig, ax = plt.subplots(figsize=(9.2, 4.8), dpi=200)
    ax.bar([i - width for i in x], observed, width, label="CHIRPS", color=TOWN_COLORS["Observed"])
    ax.bar(x, gfs, width, label="GFS", color=TOWN_COLORS["GFS"])
    ax.bar([i + width for i in x], ecmwf, width, label="ECMWF", color=TOWN_COLORS["ECMWF"])
    ax.set_ylabel("24-hour rainfall (mm)")
    ax.set_xlabel("Verification town in Kogi State")
    ax.set_xticks(list(x))
    ax.set_xticklabels(towns, rotation=20, ha="right")
    ax.set_title("9 September 2025 24-hour rainfall: CHIRPS, GFS and ECMWF")
    ax.legend(frameon=False, ncol=3, loc="upper left")
    ax.grid(axis="y", alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def make_scatter_figure(points: list[dict], path: Path) -> None:
    observed = [float(row["observed_mm"]) for row in points]
    gfs = [float(row["gfs_mm"]) for row in points]
    ecmwf = [float(row["ecmwf_mm"]) for row in points]
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 4.2), dpi=200)
    for ax, values, label, color in (
        (axes[0], gfs, "GFS", TOWN_COLORS["GFS"]),
        (axes[1], ecmwf, "ECMWF", TOWN_COLORS["ECMWF"]),
    ):
        limit = max(observed + values) * 1.08
        ax.plot([0, limit], [0, limit], color="#777777", linestyle="--", linewidth=1, label="1:1 line")
        ax.scatter(observed, values, s=55, color=color, edgecolor="white", linewidth=0.8, label=label)
        ax.set_xlim(0, limit)
        ax.set_ylim(0, limit)
        ax.set_xlabel("CHIRPS 24-hour rainfall (mm)")
        ax.set_ylabel(f"{label} 24-hour rainfall (mm)")
        ax.set_title(f"{label} versus CHIRPS")
        ax.grid(alpha=0.25)
        ax.legend(frameon=False)
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def make_architecture_figure(path: Path) -> None:
    from matplotlib.patches import FancyBboxPatch

    fig, ax = plt.subplots(figsize=(10.5, 4.8), dpi=200)
    ax.set_xlim(0, 10.5)
    ax.set_ylim(0, 5.2)
    ax.axis("off")

    def box(x, y, w, h, title, detail, color):
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.06,rounding_size=0.12",
            linewidth=1,
            edgecolor="#5b6770",
            facecolor=color,
        )
        ax.add_patch(patch)
        ax.text(x + w / 2, y + h * 0.66, title, ha="center", va="center", fontsize=9, weight="bold")
        ax.text(x + w / 2, y + h * 0.34, detail, ha="center", va="center", fontsize=7.5)

    def arrow(x1, y1, x2, y2):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="->", color="#455a64", lw=1.2))

    box(0.2, 3.4, 2.5, 1.1, "NOAA GFS", "0.25° GRIB2 and .idx", "#e8f0fe")
    box(0.2, 1.6, 2.5, 1.1, "ECMWF Open Data", "IFS HRES GRIB2", "#e6f4ea")
    box(3.2, 2.5, 2.3, 1.5, "Acquisition", "byte ranges, retrieval,\nraw-file checks", "#fff4e5")
    box(5.9, 2.5, 2.4, 1.5, "Preprocessing", "cfgrib decode, Nigeria crop,\nunits and accumulation metadata", "#f3e8fd")
    box(8.7, 2.5, 1.6, 1.5, "Storage", "NPY + JSON\nrun markers", "#e8eef2")
    box(3.2, 0.2, 2.3, 1.2, "CHIRPS v3", "daily final rnl GeoTIFF", "#fde8e8")
    box(5.9, 0.2, 2.4, 1.2, "Verification", "24–48 h totals,\nmetrics and tables", "#fdf2d0")
    box(8.7, 1.6, 1.6, 2.4, "FastAPI", "tiles, point forecasts,\nprofiles, comparison", "#e0f2f1")
    ax.text(9.5, 0.8, "Browser UI\nSVG maps, charts,\nPNG export", ha="center", va="center", fontsize=8)

    arrow(2.7, 3.95, 3.2, 3.35)
    arrow(2.7, 2.15, 3.2, 2.85)
    arrow(5.5, 3.25, 5.9, 3.25)
    arrow(8.3, 3.25, 8.7, 3.25)
    arrow(2.7, 0.8, 5.9, 0.8)
    arrow(8.3, 1.0, 8.9, 1.6)
    ax.text(5.25, 4.75, "ForecastFusion data and application workflow", ha="center", fontsize=11, weight="bold")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    verification = json.loads(VERIFICATION.read_text())
    with POINTS.open(newline="", encoding="utf-8") as handle:
        points = list(csv.DictReader(handle))

    town_figure = ASSETS / "figure_4_1_case_study_totals.png"
    scatter_figure = ASSETS / "figure_4_2_case_study_scatter.png"
    architecture_figure = ASSETS / "figure_3_1_architecture.png"
    make_town_figure(points, town_figure)
    make_scatter_figure(points, scatter_figure)
    make_architecture_figure(architecture_figure)

    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(2.54)
    section.right_margin = Cm(2.54)
    section.different_first_page_header_footer = True

    styles = document.styles
    normal = styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_after = Pt(6)
    for style_name, size in (("Title", 18), ("Heading 1", 14), ("Heading 2", 12), ("Heading 3", 12), ("Caption", 10)):
        style = styles[style_name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0, 0, 0)
    styles["Heading 1"].paragraph_format.space_before = Pt(12)
    styles["Heading 1"].paragraph_format.space_after = Pt(6)
    styles["Heading 2"].paragraph_format.space_before = Pt(10)
    styles["Heading 2"].paragraph_format.space_after = Pt(4)
    styles["Heading 3"].paragraph_format.space_before = Pt(8)
    styles["Heading 3"].paragraph_format.space_after = Pt(3)
    styles["Caption"].font.italic = True
    styles["Caption"].font.bold = False

    header = section.header.paragraphs[0]
    header.text = "ForecastFusion Research Project"
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for run in header.runs:
        run.font.name = "Times New Roman"
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(90, 90, 90)
    add_page_number(section.footer.paragraphs[0])

    settings = document.settings.element
    update_fields = OxmlElement("w:updateFields")
    update_fields.set(qn("w:val"), "true")
    settings.append(update_fields)

    for _ in range(5):
        document.add_paragraph()
    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(
        "DEVELOPMENT OF A NUMERICAL WEATHER PREDICTION VISUALISATION "
        "AND POINT FORECAST SYSTEM USING GFS AND ECMWF MODELS OVER NIGERIA"
    )
    run.bold = True
    run.font.name = "Times New Roman"
    run.font.size = Pt(16)
    document.add_paragraph()
    subtitle = document.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.add_run("A research project draft").italic = True
    for _ in range(3):
        document.add_paragraph()
    for line in (
        "BY",
        "[STUDENT NAME]",
        "[MATRICULATION NUMBER]",
        "",
        "Department of [Meteorology and Climate Science / related department]",
        "[Faculty / College]",
        "[Name of University]",
        "",
        "Supervisor: [Supervisor Name]",
        "",
        "December 2026",
    ):
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run(line)
    document.add_page_break()

    heading = document.add_heading("Declaration", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_body(
        document,
        "I hereby declare that this research project was carried out by me under the supervision of "
        "[Supervisor Name]. The work is original, and all sources of information have been acknowledged "
        "in accordance with the rules of [Name of University]. This draft does not contain fabricated data, "
        "results, or citations. Any material taken from published work has been cited in the text and listed "
        "in the references.",
    )
    document.add_paragraph()
    document.add_paragraph("Signature: ______________________________")
    document.add_paragraph("Date: ___________________________________")

    heading = document.add_heading("Certification", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_body(
        document,
        "This is to certify that this research project was carried out by [Student Name] with matriculation "
        "number [Matriculation Number] in the Department of [Department], [Name of University], and has been "
        "read and approved as meeting the requirements for the award of [Degree].",
    )
    document.add_paragraph()
    document.add_paragraph("Supervisor: ______________________________   Date: ______________")
    document.add_paragraph("Head of Department: ______________________   Date: ______________")
    document.add_paragraph("External Examiner: _______________________   Date: ______________")

    heading = document.add_heading("Dedication", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_body(document, "[Insert dedication here.]")

    heading = document.add_heading("Acknowledgements", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_body(
        document,
        "I acknowledge the open data providers whose products made this work possible: the United States "
        "National Oceanic and Atmospheric Administration for the Global Forecast System, the European Centre "
        "for Medium-Range Weather Forecasts for the IFS High-Resolution forecast, the Climate Hazards Center "
        "at the University of California, Santa Barbara for CHIRPS, and the developers of Python, FastAPI, "
        "NumPy, xarray, cfgrib, ecCodes, and the ECMWF open-data client. I also thank [Supervisor Name] and "
        "[Department] for guidance and support.",
    )

    document.add_page_break()
    heading = document.add_heading("Abstract", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_body(
        document,
        "Numerical weather prediction (NWP) products are increasingly available at no cost, but raw GRIB "
        "files, model-specific accumulation rules, and separate provider portals make them difficult for "
        "students, forecasters, and decision-makers to use together. This project developed ForecastFusion, "
        "a web-based visualisation and point-forecast system for Nigeria using the NOAA Global Forecast "
        "System (GFS 0.25°) and the ECMWF Integrated Forecasting System High-Resolution (HRES 0.25°) "
        "products. The system acquires operational runs, decodes and crops fields to Nigeria, preserves "
        "accumulation and run provenance, pins each request to the latest complete run, and serves "
        "interactive maps, point forecasts, meteograms, Skew-T profiles, precipitation outlooks, and a "
        "lead-hour-aligned GFS–ECMWF comparison. The prototype is containerised, served with FastAPI and "
        "Uvicorn, and publicly hosted behind a Caddy reverse proxy. A case study evaluated 24-hour rainfall over Kogi State "
        "for 9 September 2025 using the 00 UTC 8 September runs and CHIRPS v3.0 daily final rnl as a gridded "
        "reference. Forecast totals were computed as the difference between the 48-hour and 24-hour "
        "accumulations at six towns. GFS produced a mean absolute "
        "error of 2.22 mm, root-mean-square error of 2.83 mm, bias of −1.40 mm, and correlation of 0.28. "
        "ECMWF produced a mean absolute error of 32.38 mm, root-mean-square error of 34.83 mm, bias of "
        "+32.38 mm, and correlation of 0.84. GFS was closer to CHIRPS for this small sample, while ECMWF "
        "showed a strong wet bias. The evaluation is exploratory: it covers one event, six points, and a "
        "disaggregated satellite–reanalysis reference rather than station observations. The study "
        "demonstrates a reproducible approach to integrating and verifying open NWP products, and it "
        "identifies data completeness, accumulation handling, and local verification as priorities for "
        "further work.",
    )
    keywords = document.add_paragraph()
    keywords.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    keywords.add_run("Keywords: ").bold = True
    keywords.add_run(
        "numerical weather prediction; GFS; ECMWF HRES; forecast visualisation; point forecast; "
        "precipitation verification; CHIRPS; Nigeria."
    )

    document.add_page_break()
    heading = document.add_heading("Table of Contents", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_toc(document)
    document.add_page_break()

    heading = document.add_heading("List of Figures", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_body(document, "Figure 3.1  ForecastFusion data and application workflow")
    add_body(document, "Figure 4.1  24-hour rainfall at six Kogi towns from CHIRPS, GFS, and ECMWF")
    add_body(document, "Figure 4.2  Scatter plots of GFS and ECMWF against CHIRPS")
    add_body(document, "Figure 4.3  Weather Maps view of the ForecastFusion interface")
    add_body(document, "Figure 4.4  Point Forecast view with meteogram and Skew-T profile")
    add_body(document, "Figure 4.5  Model Comparison view for GFS and ECMWF")
    add_body(document, "Figure 4.6  Kogi Case Study view")
    document.add_page_break()

    heading = document.add_heading("List of Tables", level=1)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_body(document, "Table 3.1  Data products used in the study")
    add_body(document, "Table 3.2  Main application programming interfaces")
    add_body(document, "Table 3.3  Case-study configuration")
    add_body(document, "Table 3.4  Deployment components of the hosted system")
    add_body(document, "Table 3.5  Two-by-two contingency table for threshold verification")
    add_body(document, "Table 4.1  Forecast and reference 24-hour rainfall by town")
    add_body(document, "Table 4.2  Continuous verification scores")
    add_body(document, "Table 4.3  Threshold contingency scores")
    document.add_page_break()

    document.add_heading("CHAPTER ONE: INTRODUCTION", level=1)
    document.add_heading("1.1 Background to the Study", level=2)
    add_body(
        document,
        "Weather and climate information is central to agriculture, water management, disaster risk "
        "reduction, aviation, and public safety in Nigeria. Rainfall is particularly important because "
        "much of the country depends on rain-fed agriculture, and heavy rain can produce flash floods and "
        "riverine flooding. Rainfall over Nigeria is strongly seasonal and spatially variable, with a "
        "marked north–south gradient and substantial interannual fluctuations (Oguntunde et al., 2011; "
        "Odekunle & Adejuwon, 2007). These variations affect crop calendars, water supply, and flood risk, "
        "and smallholder farmers have reported changes in rainfall timing and reliability (Ayanlade et al., "
        "2016; Ogungbenro & Morakinyo, 2014). Numerical weather prediction (NWP) provides physically based "
        "forecasts by solving approximations of the atmospheric equations from an analysed initial state. Modern NWP "
        "has improved substantially because of better observations, data assimilation, higher resolution, "
        "and improved physical parameterisations (Bauer et al., 2015; Kalnay, 2003).",
    )
    add_body(
        document,
        "Two global systems are widely used in operational and academic settings. The NOAA Global Forecast "
        "System (GFS) is produced by the United States National Centers for Environmental Prediction and is "
        "available at 0.25° resolution on multiple cycles (NOAA National Centers for Environmental "
        "Prediction, n.d.). The ECMWF Integrated Forecasting System (IFS) High-Resolution product is "
        "produced by the European Centre for Medium-Range Weather Forecasts and is distributed through "
        "ECMWF Open Data under a Creative Commons Attribution 4.0 licence (ECMWF, n.d.-b). Both systems "
        "provide surface and upper-air fields that can support forecast visualisation and local decision "
        "support. Nigerian evaluations of global NWP products have reported event-dependent errors. "
        "Agogbuo et al. (2017) found that ECMWF, UKMET, and GFS underestimated rainfall for a widespread "
        "event over central and southern Nigeria, while Gbode et al. (2023) found displacement and timing "
        "errors in high-resolution forecasts of an African easterly wave event. Olaniyan et al. (2018) "
        "reported useful rainfall-anomaly timing from ECMWF sub-seasonal forecasts but weak representation "
        "of some dynamic features. These studies establish the need for local verification rather than "
        "assuming that a global model is uniformly skilful over Nigeria.",
    )
    add_body(
        document,
        "Despite this availability, the data are not directly usable by many end users. GFS files are "
        "large and are commonly accessed through byte-range requests against indexed GRIB2 files. ECMWF "
        "Open Data files use a different retrieval interface and file structure. Variables have different "
        "names, units, levels, and accumulation conventions. A rainfall field labelled total precipitation "
        "may represent accumulation since the start of the forecast, accumulation since the previous output "
        "time, or a rate. If these conventions are not handled explicitly, a visualisation can display a "
        "plausible but scientifically wrong rainfall total.",
    )
    add_body(
        document,
        "A second gap is the absence of an integrated local view. Users often need to compare model "
        "guidance at a town or station, inspect the vertical structure of the atmosphere, and understand "
        "how two models differ. Separate websites and charts make this task slow and can encourage "
        "inconsistent interpretation. A system that presents GFS and ECMWF on a common map, extracts point "
        "forecasts at the same location, and compares them by forecast lead time can reduce this friction. "
        "It can also make the provenance of each value visible, which is essential for teaching and for "
        "responsible use of forecasts.",
    )
    add_body(
        document,
        "Forecast visualisation is not a substitute for verification. A system should state what was "
        "forecast, which run was used, how accumulation was computed, and how the forecast compares with an "
        "independent reference. Verification against rain gauges is preferable, but gauge records are often "
        "incomplete or unavailable for a specific event. Gridded references such as CHIRPS provide a "
        "consistent spatial alternative, provided their limitations are stated. CHIRPS combines satellite "
        "infrared estimates with station information and is available as daily fields at 0.05° resolution "
        "(Funk et al., 2015).",
    )

    document.add_heading("1.2 Statement of the Problem", level=2)
    add_body(
        document,
        "There is no simple, locally oriented platform that integrates GFS and ECMWF forecasts for Nigeria, "
        "handles their different accumulation conventions, supports point and vertical-profile inspection, "
        "and presents model differences in a consistent way. Raw GRIB2 products require specialised "
        "software; provider portals are not designed for side-by-side local comparison; and a user without "
        "meteorological training may not notice that two rainfall values refer to different accumulation "
        "windows. In addition, operational systems can silently mix runs or publish incomplete fields, "
        "which undermines reproducibility.",
    )
    add_body(
        document,
        "The problem addressed here is therefore both technical and interpretive: to build a reproducible "
        "pipeline that converts open NWP data into scientifically defensible visual and point products, and "
        "to demonstrate how the resulting forecasts can be compared with a gridded rainfall reference for a "
        "specific Nigerian event without overstating the strength of a small sample.",
    )

    document.add_heading("1.3 Aim and Objectives", level=2)
    add_body(
        document,
        "The aim of this study is to develop a numerical weather prediction visualisation and point forecast "
        "system using GFS and ECMWF models over Nigeria, and to evaluate an illustrative 24-hour rainfall "
        "case study over Kogi State.",
    )
    add_body(document, "The specific objectives are to:", bold_lead="")
    add_bullets(
        document,
        [
            "design and implement a reproducible GFS–ECMWF pipeline and web-based system that acquires, decodes, crops, stores, visualises, and compares forecasts over Nigeria, including maps, point forecasts, meteograms, Skew-T profiles, a Kogi outlook, and lead-hour-aligned model comparison;",
            "evaluate 24-hour rainfall for 9 September 2025 against CHIRPS v3.0 daily final rnl at six Kogi towns using continuous and threshold verification metrics; and",
            "document the architecture, hosting and deployment procedure, quality assurance, limitations, and reproducibility of the workflow.",
        ],
    )
    add_body(document, "The research questions are:", bold_lead="")
    add_bullets(
        document,
        [
            "Can heterogeneous GFS and ECMWF products be integrated into a consistent Nigeria-focused visualisation and point-forecast system?",
            "How do GFS and ECMWF 24-hour rainfall totals compare with CHIRPS for the selected 9 September 2025 case?",
            "What do the results and system limitations imply for the operational or academic use of open NWP products in Nigeria?",
        ],
    )

    document.add_heading("1.4 Scope and Delimitations", level=2)
    add_body(
        document,
        "The study covers the land area of Nigeria, operationally represented by a bounding domain of "
        "3–15°N and 1.5–15.5°E. It includes GFS 0.25° and ECMWF HRES 0.25° deterministic forecasts. The "
        "implemented interface supports precipitation, 2 m temperature, 2 m dew point, 2 m relative "
        "humidity, mean sea level pressure, 10 m wind speed, selected pressure-level temperature and "
        "humidity, 500 hPa geopotential height, and CAPE where the providers supply the field. The case "
        "study is limited to 24-hour rainfall; it does not evaluate sub-daily timing, wind, temperature, "
        "or severe-weather indices.",
    )
    add_body(
        document,
        "The study does not claim to replace official warnings from the Nigerian Meteorological Agency "
        "(Nigerian Meteorological Agency, n.d.) or other mandated authorities. It is a research and "
        "visualisation prototype. Verification uses one "
        "event, six towns, and a gridded reference rather than a dense rain-gauge network. The results are "
        "therefore illustrative and should not be generalised into a statement that one model is universally "
        "better than the other over Nigeria.",
    )

    document.add_heading("1.5 Significance of the Study", level=2)
    add_body(
        document,
        "The study contributes a practical example of how open NWP data can be turned into transparent "
        "products for a developing-country context. It demonstrates correct handling of accumulated "
        "precipitation, explicit run pinning, and comparison by lead time. For students, it provides a "
        "reproducible teaching platform; for forecasters, it offers a quick way to inspect model agreement; "
        "and for researchers, it identifies where verification and data engineering need further work. The "
        "case study also illustrates the danger of interpreting a single rainfall total without checking the "
        "reference dataset and the sample size.",
    )

    document.add_heading("1.6 Study Area", level=2)
    add_body(
        document,
        "Nigeria lies in West Africa, approximately between 4°N and 14°N and between 2°E and 15°E. The "
        "country experiences a marked north–south rainfall gradient, with a shorter rainy season in the "
        "north and a longer season in the south (Odekunle & Adejuwon, 2007; Ogungbenro & Morakinyo, 2014). "
        "The case study focuses on Kogi State in north-central "
        "Nigeria, approximately 6.3–8.8°N and 5.2–7.8°E. Kogi contains the confluence of the Niger and Benue "
        "rivers and includes Lokoja, Idah, Kabba, Okene, Ankpa, and Ajaokuta. The state is relevant for "
        "rainfall and flood monitoring because of its river network and its position between the humid south "
        "and the drier north.",
    )

    document.add_heading("1.7 Definition of Terms", level=2)
    add_bullets(
        document,
        [
            "Numerical weather prediction (NWP): the use of mathematical models of the atmosphere to produce future weather fields from an initial analysed state.",
            "GFS: the NOAA/NCEP Global Forecast System, a global deterministic forecast model.",
            "ECMWF HRES: the high-resolution deterministic configuration of the ECMWF Integrated Forecasting System.",
            "Lead time: the interval between a model initialisation and a forecast valid time.",
            "Accumulated precipitation: rainfall or precipitation amount accumulated over a stated window, rather than an instantaneous rate.",
            "Point forecast: a forecast extracted for a specific latitude and longitude from a gridded model field.",
            "Gridded reference: an areal rainfall product used for comparison when station observations are unavailable.",
            "Model comparison: the side-by-side presentation of two model forecasts aligned by lead time.",
        ],
    )

    document.add_heading("1.8 Organisation of the Study", level=2)
    add_body(
        document,
        "Chapter One introduces the problem, aim, objectives, scope, and study area. Chapter Two reviews NWP, "
        "the GFS and ECMWF systems, forecast visualisation, point forecasting, and verification. Chapter "
        "Three describes the data, methods, system architecture, and case-study design. Chapter Four "
        "presents the implemented system and the results of the 9 September 2025 verification. Chapter Five "
        "summarises the work, draws conclusions, and makes recommendations for further development.",
    )

    document.add_page_break()
    document.add_heading("CHAPTER TWO: LITERATURE REVIEW", level=1)
    document.add_heading("2.1 Numerical Weather Prediction", level=2)
    add_body(
        document,
        "NWP models solve discretised forms of the equations governing atmospheric motion, including the "
        "conservation of momentum, mass, and energy, together with moisture and tracer equations. Because "
        "the equations cannot be solved exactly at all scales, models use numerical grids, time stepping, "
        "and physical parameterisations for processes such as radiation, turbulence, convection, and cloud "
        "microphysics (Kalnay, 2003). Forecast skill depends on the initial analysis, model resolution, "
        "physical realism, and the growth of small initial errors.",
    )
    add_body(
        document,
        "Atmospheric predictability is finite. Lorenz (1963) showed that small differences in initial "
        "conditions can grow into large forecast differences, a result that underpins ensemble forecasting "
        "and the interpretation of deterministic forecasts. A single deterministic forecast should "
        "therefore be treated as one possible evolution rather than a certain outcome, especially for "
        "convective rainfall. This study uses deterministic GFS and ECMWF forecasts but presents them as "
        "guidance and compares them explicitly rather than implying certainty.",
    )
    add_body(
        document,
        "Forecast verification is the process of comparing forecasts with observations or a reference "
        "analysis. Continuous variables are often assessed with mean error, mean absolute error, and "
        "root-mean-square error, while categorical events such as rainfall above a threshold are assessed "
        "with contingency-table measures (Jolliffe & Stephenson, 2012; Wilks, 2019). Verification is "
        "sensitive to the reference dataset, the sample size, and the spatial scale of the comparison. A "
        "small number of points can illustrate behaviour but cannot establish general model superiority.",
    )

    document.add_heading("2.2 The Global Forecast System", level=2)
    add_body(
        document,
        "The GFS is a global deterministic model operated by NOAA/NCEP. The 0.25° product is distributed in "
        "GRIB2 files with companion index files that list the byte offset of each message. This design "
        "allows users to retrieve only the required fields with HTTP range requests instead of downloading "
        "a complete forecast file (NOAA National Centers for Environmental Prediction, n.d.). The model is "
        "run at 00, 06, 12, and 18 UTC and provides surface and pressure-level fields on forecast horizons "
        "that extend beyond several days.",
    )
    add_body(
        document,
        "For precipitation, the GFS APCP field is an accumulation since the start of the forecast. The "
        "accumulation window must be read from the GRIB message metadata or the index line. A 24–48 hour "
        "total cannot be obtained from the f048 APCP field alone if that field is accumulated from "
        "initialisation; the f024 accumulation must be subtracted. The system described in this project "
        "prefers the since-initialisation accumulation and stores the start and end hours with each field, "
        "so that the frontend can label the window correctly.",
    )

    document.add_heading("2.3 The ECMWF Integrated Forecasting System", level=2)
    add_body(
        document,
        "The ECMWF IFS is a global model with advanced data assimilation and physical parameterisations. The "
        "high-resolution deterministic product is distributed through ECMWF Open Data, with surface and "
        "pressure-level fields and a documented attribution requirement (ECMWF, n.d.-a; ECMWF, n.d.-b). "
        "Open Data is convenient for research, but the archive window and file structure differ from GFS. "
        "For historical cases, the provider's cloud replicas or archive services are needed.",
    )
    add_body(
        document,
        "ECMWF total precipitation is also accumulated, but the field must be converted from metres to "
        "millimetres and its accumulation window must be interpreted consistently. In this project, the "
        "preprocessor converts the GRIB values and writes metadata such as init time, valid time, run tag, "
        "and accumulation type. The 24-hour case-study total is computed as the difference between the "
        "f048 and f024 fields, which is equivalent to a 24–48 hour accumulation when both fields are "
        "accumulated from initialisation.",
    )

    document.add_heading("2.4 Precipitation Accumulation and Forecast Interpretation", level=2)
    add_body(
        document,
        "Accumulated precipitation is a frequent source of error in weather applications. A model may "
        "output a field accumulated over 0–3 hours, 6–9 hours, or 0–24 hours depending on the provider and "
        "the forecast step. Some fields are rates, others are totals; some use millimetres, others metres. "
        "If an application simply displays the raw field, a user may compare a 3-hour total with a 24-hour "
        "total and draw an invalid conclusion. The problem becomes worse when two models are placed side by "
        "side.",
    )
    add_body(
        document,
        "The correct approach is to record the accumulation interval with every field, compute totals only "
        "from fields with compatible windows, and display the interval in the interface. For the case study, "
        "the target is the 24-hour period from 00 UTC on 9 September to 00 UTC on 10 September 2025. Let "
        "P(φ, λ, t) denote accumulated precipitation at latitude φ, longitude λ, and valid time t, and let "
        "t₀ be the initialisation time. From the 00 UTC 8 September run, t₀ + 24 h is the start of the "
        "target period and t₀ + 48 h is the end. The required total is therefore:",
    )
    add_equation(document, "R₂₄(φ, λ) = P(φ, λ, t₀ + 48 h) − P(φ, λ, t₀ + 24 h)", "2.1")
    add_body(
        document,
        "Equation 2.1 is valid only when both fields are accumulated from the same initialisation time. "
        "The same rule is applied to both GFS and ECMWF, and the accumulation window is recorded with each "
        "field so that the interface cannot present a value without its time context.",
    )

    document.add_heading("2.5 Forecast Visualisation and Decision Support", level=2)
    add_body(
        document,
        "Visualisation converts gridded forecasts into forms that people can interpret: maps for spatial "
        "patterns, line charts for time series, meteograms for point forecasts, and thermodynamic diagrams "
        "such as the Skew-T log-P for vertical structure. A well-designed interface should show units, "
        "valid times, model run information, and data attribution. It should also avoid implying more "
        "precision than the underlying model can support.",
    )
    add_body(
        document,
        "Web technologies make it possible to serve lightweight vector graphics and pre-rendered map tiles "
        "without requiring desktop GIS software. A practical system can use a Python backend to decode and "
        "crop fields, then deliver JSON and SVG to a browser. This approach keeps the client simple and makes "
        "the same data available to different frontends, while allowing the server to enforce consistent "
        "units, accumulation rules, and run selection.",
    )

    document.add_heading("2.6 Point Forecasts and Spatial Sampling", level=2)
    add_body(
        document,
        "A point forecast is usually extracted from the nearest grid cell or by interpolating between "
        "surrounding cells. Nearest-cell sampling is transparent and reproducible, but it represents an "
        "area rather than a station and can differ from local conditions, especially in areas of complex "
        "terrain or convective rainfall. Bilinear interpolation can produce smoother fields but may create "
        "values that are not physically meaningful for accumulated precipitation. This study uses "
        "nearest-cell sampling, consistent with earlier Nigerian NWP evaluations (Agogbuo et al., 2017), "
        "and states the method in the interface and metadata. For a requested point (φ, λ) and grid-cell "
        "centres (φᵢ, λᵢ), the selected cell is:",
    )
    add_equation(
        document,
        "i* = arg minᵢ √[(φ − φᵢ)² + ((λ − λᵢ) cos φ)²]",
        "2.2",
    )
    add_body(
        document,
        "The returned grid-cell coordinates are displayed to the user so that the sampling location is "
        "explicit.",
    )
    add_body(
        document,
        "The limitation is particularly relevant for Kogi, where the Niger–Benue confluence, hills, and "
        "land-surface contrasts can produce local variations below the effective resolution of a global "
        "model. A point value should therefore be interpreted as a grid-scale indication, not a gauge "
        "measurement. This is one reason the case study uses several towns and a gridded reference rather "
        "than a single location.",
    )

    document.add_heading("2.7 Model Comparison", level=2)
    add_body(
        document,
        "Comparing models is useful because agreement suggests robustness, while disagreement highlights "
        "uncertainty. However, a comparison is only valid if the forecasts refer to the same variable, "
        "level, accumulation window, and lead time. If GFS is initialised at 18 UTC and ECMWF at 12 UTC, "
        "the same calendar valid time corresponds to different lead times. Aligning by lead hour preserves "
        "the forecast horizon but produces different valid times; aligning by valid time preserves the "
        "calendar time but mixes different lead times. The system must make this choice explicit.",
    )
    add_body(
        document,
        "This project compares by lead hour. The interface reports each model's run and initialisation time, "
        "and it shows a difference only when both models provide the same variable at the same lead hour. "
        "Missing values remain missing rather than being silently filled. This design supports honest "
        "interpretation and is consistent with the reproducibility aims of the study.",
    )

    document.add_heading("2.8 Verification and Reference Data", level=2)
    add_body(
        document,
        "Verification requires a reference with known limitations. Rain gauges measure precipitation at a "
        "point, but gauge networks are sparse and records may be delayed or incomplete. Gridded products "
        "such as CHIRPS provide spatially complete fields by blending satellite estimates with available "
        "station data. CHIRPS v3.0 daily final rnl is a 0.05° product that uses ERA5 for temporal "
        "disaggregation, while the sat product uses IMERG Late for that purpose (Funk et al., 2015; "
        "Hersbach et al., 2020). The "
        "rnl product was selected here because it is the final product intended for historical monitoring "
        "and because the event date was available in the archive.",
    )
    add_body(
        document,
        "CHIRPS is not a gauge observation. Its daily values are gridded estimates, and the disaggregation "
        "step can introduce timing and magnitude errors. A comparison against CHIRPS therefore tests how "
        "well a model reproduces a gridded reference, not how well it matches a local rain gauge. The "
        "interpretation in this study is framed accordingly.",
    )

    document.add_heading("2.9 Nigeria Context and Research Gap", level=2)
    add_body(
        document,
        "Nigerian empirical work provides the closest regional evidence for this study. Agogbuo et al. "
        "(2017) evaluated ECMWF, UKMET, GFS, and WRF for a widespread rainfall event on 21 March 2015 and "
        "reported that the global models underestimated rainfall, with critical success index values below "
        "10% for amounts above 25 mm. Gbode et al. (2023) verified convection-permitting forecasts for "
        "23–26 August 2017 and found displacement and timing errors in heavy rainfall associated with an "
        "African easterly wave. Olaniyan et al. (2018) found that ECMWF sub-seasonal forecasts captured "
        "some rainfall-anomaly timing over Nigeria but represented the 700 hPa wind strength poorly. These "
        "studies show that forecast error is event-dependent and that local verification is necessary; "
        "they focus on model skill rather than on an integrated delivery platform or accumulation "
        "provenance.",
    )
    add_body(
        document,
        "Nigeria has a strong need for accessible forecast information, but local research and operational "
        "practice often rely on global products without a common verification framework. Open data have "
        "lowered the barrier to entry, yet the engineering work required to decode, quality-control, and "
        "present the data remains substantial. A prototype that stops at a static plot or a single model "
        "would not demonstrate accumulation provenance, run alignment, or lead-time comparison, which are "
        "the gaps addressed here.",
    )
    add_body(
        document,
        "The present study addresses this gap by building a reproducible pipeline and a user-facing system, "
        "then testing it on a specific rainfall event with a clearly stated reference. It does not attempt a "
        "national climatological verification, which would require a multi-year archive and a dense "
        "observation network. Instead, it demonstrates a method that can be extended to those larger "
        "evaluations.",
    )

    document.add_page_break()
    document.add_heading("CHAPTER THREE: METHODOLOGY", level=1)
    document.add_heading("3.1 Research Design", level=2)
    add_body(
        document,
        "The study used an applied, experimental design. A software prototype was developed to acquire, "
        "process, store, and visualise GFS and ECMWF forecasts. The prototype was then used to generate a "
        "case-study comparison for 9 September 2025. The design combined data engineering, web development, "
        "and quantitative verification. Development followed an iterative cycle of implementation, "
        "regression testing, and local inspection.",
    )
    add_body(
        document,
        "The design is applied and instrumental: the application is both a practical artefact and a means "
        "of examining how open NWP data behave for a Nigerian rainfall event. Forecast verification follows "
        "standard continuous and contingency-table methods (Jolliffe & Stephenson, 2012; Wilks, 2019), "
        "while the case-study interpretation is bounded by the small sample. Statements about the "
        "implemented system are based on the author's source code, archived verification outputs, and "
        "documented deployment configuration; external scientific and technical claims are cited in the "
        "text. This separation keeps project-specific observations distinct from published evidence.",
    )

    document.add_heading("3.2 Data Sources", level=2)
    add_body(
        document,
        "Three primary data products were used: GFS 0.25° forecasts, ECMWF HRES 0.25° forecasts, and CHIRPS "
        "v3.0 daily final rnl. The forecast cases used the 00 UTC 8 September 2025 cycle, and the data were "
        "retrieved from the providers' archives in December 2026. Table 3.1 summarises their roles.",
    )
    add_table(
        document,
        ["Product", "Provider", "Resolution", "Use in this study"],
        [
            ["GFS 0.25°", "NOAA/NCEP", "0.25° global grid", "Operational maps, point forecasts, and case-study rainfall"],
            ["ECMWF HRES 0.25°", "ECMWF Open Data", "0.25° global grid", "Operational maps, point forecasts, and case-study rainfall"],
            ["CHIRPS v3.0 daily final rnl", "UCSB Climate Hazards Center", "0.05° daily", "Gridded reference for 9 September 2025"],
            ["Nigeria and Kogi boundaries", "Project configuration", "Vector bounds", "Spatial cropping and town extraction"],
        ],
        "Table 3.1  Data products used in the study",
    )
    add_body(
        document,
        "The GFS product is public domain (NOAA National Centers for Environmental Prediction, n.d.). "
        "ECMWF Open Data are distributed under CC BY 4.0 (ECMWF, n.d.-b), and CHIRPS is cited to the "
        "Climate Hazards Center (Funk et al., 2015). The system displays attribution strings with the model "
        "metadata so that users can identify the source. For the historical case study, the ECMWF AWS "
        "archive initially returned rate-limit responses; the precipitation-only case was therefore "
        "retrieved from the Google Cloud replica. The selected source and retrieval settings are recorded "
        "in the case-study manifest.",
    )

    document.add_heading("3.3 Data Acquisition", level=2)
    document.add_heading("3.3.1 GFS byte-range retrieval", level=3)
    add_body(
        document,
        "For each requested forecast hour, the downloader reads the GFS index file and identifies the byte "
        "offset of each required message. It then issues an HTTP range request for that message only. This "
        "avoids downloading the complete forecast file. The downloader selects the APCP accumulation that "
        "starts at the model initialisation time, rather than a shorter window that may appear first in the "
        "index. The index and requested variables are logged for reproducibility.",
    )
    document.add_heading("3.3.2 ECMWF Open Data retrieval", level=3)
    add_body(
        document,
        "ECMWF fields were retrieved with the ecmwf-opendata client. The client was configured with an "
        "explicit source and stream for historical runs. For the case study, the source was the Google "
        "Cloud replica and the stream was 'oper'; only total precipitation was requested to keep the "
        "archive size and download time manageable. The retrieval produced one surface GRIB2 file per "
        "step, which was then decoded locally. The source choice was necessary because requests to the AWS "
        "replica were rate-limited during the retrieval window, and the manifest records the source to "
        "preserve provenance.",
    )
    document.add_heading("3.3.3 CHIRPS retrieval", level=3)
    add_body(
        document,
        "The CHIRPS daily final rnl GeoTIFF for 9 September 2025 was downloaded from the Climate Hazards "
        "Center archive (University of California, Santa Barbara, Climate Hazards Center, n.d.). The global "
        "file was read with a TIFF decoder, converted to a floating-point array, "
        "cropped to the Nigeria domain, and saved as a NumPy array with accompanying metadata. The metadata "
        "record the source URL, SHA-256 checksum, date, units, grid resolution, and missing-value code.",
    )

    document.add_heading("3.4 Preprocessing", level=2)
    add_body(
        document,
        "GRIB2 fields were decoded with cfgrib and xarray (Hoyer & Hamman, 2017), cropped to the Nigeria domain, and standardized "
        "into NumPy arrays. Each array is accompanied by a JSON document containing the variable name, "
        "description, units, level, run date, cycle, init time, valid time, forecast hour, grid bounds, "
        "shape, data range, missing value, and accumulation window. Standardizing the metadata is essential "
        "because the two providers use different naming conventions.",
    )
    add_body(
        document,
        "The preprocessing stage also normalizes units. GFS APCP values in kg m⁻² are numerically equivalent "
        "to millimetres and are stored as millimetres. ECMWF total precipitation is converted from metres to "
        "millimetres. Accumulated fields are labelled as accumulated since initialisation, with explicit "
        "start and end hours. A completeness check runs before a run is marked as published; it verifies "
        "that the required fields and JSON sidecars exist for every requested step. This prevents a partial "
        "download from replacing a complete run in the user interface.",
    )
    add_figure(
        document,
        architecture_figure,
        "Figure 3.1  ForecastFusion data and application workflow",
        6.2,
    )

    document.add_heading("3.5 System Architecture", level=2)
    add_body(
        document,
        "ForecastFusion uses a Python backend built with FastAPI (Ramírez, n.d.) and served by Uvicorn "
        "(Encode OSS Ltd., n.d.), with a browser frontend built with HTML, CSS, and JavaScript. The backend "
        "reads preprocessed arrays, renders map tiles, extracts point forecasts, builds vertical profiles, "
        "and exposes comparison data as JSON. The frontend draws maps and charts with SVG, which keeps the "
        "interface lightweight and allows high-quality PNG export.",
    )
    add_body(
        document,
        "Each request is pinned to the latest complete run for the requested model. A run is considered "
        "complete when a marker file is present and the required fields have passed validation. If no run "
        "is complete, the system can fall back to a legacy run with the widest field coverage, but the "
        "comparison endpoint does not silently substitute an older run for a missing model. This behaviour "
        "keeps the displayed run identifier consistent with the data used.",
    )
    add_table(
        document,
        ["Endpoint", "Purpose"],
        [
            ["/api/models", "Returns available models, variables, steps, and run provenance"],
            ["/api/steps", "Returns available forecast steps for a model and variable"],
            ["/api/meteogram", "Returns a point time series for selected variables"],
            ["/api/profile", "Returns pressure-level temperature, humidity, wind, and height"],
            ["/api/compare", "Returns lead-hour-aligned GFS and ECMWF values and differences"],
            ["/api/kogi-outlook", "Returns a Kogi-focused precipitation outlook"],
            ["/api/tile/...", "Returns a rendered map tile for a variable and step"],
        ],
        "Table 3.2  Main application programming interfaces",
    )
    add_body(
        document,
        "The comparison response includes the model run, initialisation time, grid cell, attribution, "
        "per-variable values, and differences. It returns null for a variable that is not available at a "
        "given step. The steps are the union of precipitation steps from both models, excluding the zero "
        "hour. The frontend displays the run identifiers and warns when a model is unavailable.",
    )

    document.add_heading("3.6 Point Forecast Products", level=2)
    add_body(
        document,
        "The point forecast uses the nearest grid cell to the requested latitude and longitude. The system "
        "returns the grid-cell coordinates so that the user can see the sampling location. Meteograms show "
        "precipitation, temperature, dew point, relative humidity, wind speed, and mean sea level pressure "
        "over the available lead times. The Skew-T log-P profile combines pressure-level temperature, dew "
        "point, wind, and geopotential height and includes parcel and stability diagnostics where the "
        "required fields are available.",
    )
    add_body(
        document,
        "For accumulated precipitation, the interface reports both the value and the accumulation window. "
        "This is a deliberate design choice: a value without its window is ambiguous. The system also "
        "supports PNG export of the meteogram, Skew-T, and comparison chart so that figures can be used in "
        "reports and presentations.",
    )

    document.add_heading("3.7 GFS–ECMWF Comparison", level=2)
    add_body(
        document,
        "The comparison endpoint samples precipitation, 2 m temperature, and 10 m wind speed at the same "
        "location from both models. It aligns the series by forecast lead hour, because the latest "
        "available runs may have different initialisation times. For each lead hour, the response reports "
        "the GFS value, the ECMWF value, the valid time for each model, and the difference GFS − ECMWF. "
        "Differences are returned only when both values are finite; otherwise the difference is null.",
    )
    add_body(
        document,
        "The frontend presents the comparison in two stacked chart panels. The upper panel uses grouped bars "
        "for accumulated precipitation, and the lower panel uses lines for 2 m temperature. A table gives the "
        "lead hour, valid times, precipitation with accumulation windows, temperature, and differences. "
        "The design allows a user to see both the numerical values and the temporal pattern without hiding "
        "missing data.",
    )

    document.add_heading("3.8 Case-Study Design", level=2)
    add_body(
        document,
        "The case study targets 9 September 2025, a day with widespread rainfall over Kogi State in the "
        "CHIRPS record. The forecast initialisation is 00 UTC on 8 September 2025. The 24-hour target "
        "period is 00 UTC 9 September to 00 UTC 10 September. The forecast total is computed with Equation "
        "2.1. Six towns are used: Lokoja, Okene, Idah, Kabba, Ankpa, and Ajaokuta. At each town, the model "
        "value is sampled from the nearest 0.25° grid cell and the CHIRPS value is sampled from the "
        "nearest 0.05° cell, using Equation 2.2.",
    )
    add_body(
        document,
        "The six towns were selected purposively, not randomly. They span the north–south and east–west "
        "extent of Kogi and include the state capital and communities near the Niger–Benue confluence. "
        "Purposive selection is appropriate for an exploratory event study, but it does not support "
        "population inference. Nearest-neighbour sampling also matches earlier Nigerian NWP evaluations "
        "(Agogbuo et al., 2017), which makes the comparison method transparent and reproducible.",
    )
    add_table(
        document,
        ["Item", "Configuration"],
        [
            ["Case-study date", "9 September 2025"],
            ["Forecast initialisation", "00 UTC 8 September 2025"],
            ["Lead window", "24–48 hours"],
            ["Forecast total", "P(t₀ + 48 h) − P(t₀ + 24 h)"],
            ["Models", "GFS 0.25° and ECMWF HRES 0.25°"],
            ["Reference", "CHIRPS v3.0 daily final rnl, 0.05°"],
            ["Verification points", "Lokoja, Okene, Idah, Kabba, Ankpa, Ajaokuta"],
            ["Sampling design", "Purposive; nearest 0.25° model cell and 0.05° CHIRPS cell"],
            ["Variables verified", "24-hour precipitation"],
        ],
        "Table 3.3  Case-study configuration",
    )
    add_body(
        document,
        "Only precipitation was archived for the case study. This was sufficient for the verification "
        "objective and reduced the download volume. The operational system itself supports additional "
        "variables, but the case-study archive should not be presented as a complete atmospheric "
        "reanalysis.",
    )

    document.add_heading("3.9 Hosting and Deployment", level=2)
    add_body(
        document,
        "The application was packaged as a small containerised service so that the validated local system "
        "could be reproduced on a Linux host. Docker Compose (Docker Inc., n.d.) defines three services. "
        "The 'web' service runs Uvicorn (Encode OSS Ltd., n.d.) with the FastAPI application (Ramírez, "
        "n.d.) on port 8000 and exposes a health endpoint at '/api/health'. The 'ingest' service runs the "
        "download and preprocessing loop every 1800 seconds. The 'caddy' service terminates TLS and "
        "reverse-proxies requests to 'web:8000'; Caddy obtains and renews certificates automatically when "
        "a public domain is configured (Caddy, n.d.).",
    )
    add_table(
        document,
        ["Component", "Implementation", "Function"],
        [
            ["Web application", "FastAPI + Uvicorn, two workers", "Serves the interface, map tiles, point forecasts, profiles, and JSON APIs"],
            ["Ingestion worker", "Python 'ingest.py --loop --interval 1800'", "Downloads, decodes, validates, and atomically publishes GFS and ECMWF runs"],
            ["Reverse proxy", "Caddy 2", "Terminates HTTPS, compresses responses, adds security headers, proxies to the web service"],
            ["Persistent storage", "Docker named volume 'forecast_data'", "Keeps preprocessed arrays, metadata, and run markers across container restarts"],
            ["Health monitoring", "Container health check on '/api/health'", "Allows the proxy to start only after the web service is ready"],
        ],
        "Table 3.4  Deployment components of the hosted system (source: repository Compose configuration)",
    )
    add_body(
        document,
        "The deployment procedure is: clone the repository, create a '.env' file with the public domain, "
        "and run 'docker compose up -d --build'. The first ingestion takes several minutes and is monitored "
        "with 'docker compose logs -f ingest'; readiness is checked at '/api/health' and '/api/models'. "
        "Updates use 'git pull' followed by a rebuild, while the named data volume preserves the "
        "preprocessed archive. The public demonstration instance is reachable at "
        "https://forecastfusion.giize.com. The host provider is deliberately not treated as part of the "
        "scientific method; the reproducible unit is the Compose configuration and its environment file.",
    )
    add_body(
        document,
        "The web process is stateless with respect to forecasts: it reads files written by the ingestion "
        "worker and does not maintain a database. This separation reduces the risk of a web restart "
        "corrupting the archive and makes the system easy to reproduce. The basemap uses OpenStreetMap "
        "tiles, which require visible attribution to OpenStreetMap contributors (OpenStreetMap "
        "contributors, n.d.). The interface includes that attribution in the map footer.",
    )

    document.add_heading("3.10 Verification Metrics", level=2)
    add_body(
        document,
        "Let Fᵢ and Oᵢ denote the forecast and reference rainfall for verification pair i, with i = 1, …, "
        "n and n = 6 towns. A positive error means that the forecast is wetter than the reference. The "
        "mean error (bias), mean absolute error (MAE), and root-mean-square error (RMSE) are:",
    )
    add_equation(document, "Bias = (1/n) Σᵢ (Fᵢ − Oᵢ)", "3.1")
    add_equation(document, "MAE = (1/n) Σᵢ |Fᵢ − Oᵢ|", "3.2")
    add_equation(document, "RMSE = √[(1/n) Σᵢ (Fᵢ − Oᵢ)²]", "3.3")
    add_body(
        document,
        "The Pearson product-moment correlation coefficient was also computed. Let F̄ and Ō be the sample "
        "means of the forecasts and references. Then:",
    )
    add_equation(
        document,
        "r = Σᵢ (Fᵢ − F̄)(Oᵢ − Ō) / √[Σᵢ (Fᵢ − F̄)² · Σᵢ (Oᵢ − Ō)²]",
        "3.4",
    )
    add_body(
        document,
        "Correlation measures linear association, not bias or amplitude error. It is therefore reported "
        "alongside MAE, RMSE, and bias, and it is interpreted cautiously because n is small and the "
        "reference values occupy a narrow range.",
    )
    add_body(
        document,
        "For rainfall thresholds τ ∈ {1, 10, 25, 50} mm, a 2 × 2 contingency table was constructed:",
    )
    add_table(
        document,
        ["", "Observed ≥ τ", "Observed < τ"],
        [
            ["Forecast ≥ τ", "a (hit)", "b (false alarm)"],
            ["Forecast < τ", "c (miss)", "d (correct negative)"],
        ],
        "Table 3.5  Two-by-two contingency table for threshold verification",
    )
    add_body(
        document,
        "The probability of detection (POD), false-alarm ratio (FAR), critical success index (CSI), and "
        "frequency bias are:",
    )
    add_equation(document, "POD = a / (a + c)", "3.5")
    add_equation(document, "FAR = b / (a + b)", "3.6")
    add_equation(document, "CSI = a / (a + b + c)", "3.7")
    add_equation(document, "Frequency bias = (a + b) / (a + c)", "3.8")
    add_body(
        document,
        "When a denominator is zero, the score is reported as undefined rather than as zero. This prevents "
        "a sample with no observed events from producing a misleading perfect score. Because n = 6, the "
        "scores are descriptive and no significance test or confidence interval is used to support a "
        "population-level claim.",
    )

    document.add_heading("3.11 Quality Assurance", level=2)
    add_body(
        document,
        "The repository includes regression tests for accumulation selection, nearest-cell sampling, run "
        "pinning, staging completeness, comparison alignment, ECMWF metadata, and case-study arithmetic. "
        "The test suite was run with Python's unittest framework. The JavaScript was checked with Node's "
        "syntax checker. The system was also exercised locally against operational data and against the "
        "case-study archive.",
    )
    add_body(
        document,
        "The tests cover logic that is easy to get wrong: preferring a since-initialisation APCP window, "
        "rejecting an incomplete run, masking missing cells, and handling a model that is absent from the "
        "comparison. Passing tests do not prove that a forecast is correct, but they reduce the risk of "
        "engineering errors that could masquerade as scientific results.",
    )

    document.add_heading("3.12 Ethical and Legal Considerations", level=2)
    add_body(
        document,
        "The study uses open data and does not collect personal information. Model attribution is displayed "
        "in the interface and documented in this report. ECMWF Open Data are used under CC BY 4.0, and CHIRPS "
        "is cited to the Climate Hazards Center. The system does not issue official warnings and should not "
        "be used as the sole basis for life-safety decisions. Results are reported with their limitations, "
        "and no data or citations were fabricated.",
    )

    document.add_heading("3.13 Methodological Adequacy and Limitations", level=2)
    add_body(
        document,
        "The methodology is adequate for the stated aim: an applied, exploratory evaluation of a working "
        "prototype. It uses standard verification equations (Jolliffe & Stephenson, 2012; Wilks, 2019), "
        "explicit accumulation handling, a documented reference product (Funk et al., 2015), and archived "
        "provenance. The engineering claims are supported by regression tests and by direct inspection of "
        "the hosted interface. The case-study claims are supported by the generated verification output, not "
        "by visual impression alone.",
    )
    add_body(
        document,
        "The design is not adequate for a national ranking of GFS and ECMWF. The sample contains one event, "
        "one forecast cycle, and six purposively selected towns. CHIRPS is a gridded reference, not a gauge "
        "network, and nearest-cell sampling does not resolve local terrain or convective-scale variability. "
        "The sample is too small for inferential tests, and the study does not include ensemble or "
        "probabilistic verification. Earlier Nigerian event studies used denser station networks or "
        "convection-permitting models (Agogbuo et al., 2017; Gbode et al., 2023), but they were also "
        "event-based. The present contribution is therefore the reproducible integration and transparent "
        "verification workflow, not a general statement that one model is better.",
    )
    add_body(
        document,
        "Four threats to validity are acknowledged. Internal validity is protected by unit checks, "
        "accumulation metadata, run pinning, and tests. External validity is limited by the single Kogi "
        "event. Construct validity is limited because CHIRPS measures a gridded estimate rather than a "
        "gauge. Statistical validity is limited by n = 6. These threats are stated in the results and are "
        "not hidden by the precision of the scores.",
    )

    document.add_heading("3.14 Data and Code Availability", level=2)
    add_body(
        document,
        "The application source, preprocessing scripts, verification scripts, and regression tests are "
        "maintained in the project repository at https://github.com/jcodes5/Forecast_project.git. The case-"
        "study archive is stored under 'data/case_studies/20250909/', including the reference metadata, "
        "preprocessed model fields, run markers, manifest, 'verification.json', and 'points.csv'. Raw GRIB "
        "and GeoTIFF files can be regenerated with the documented retrieval commands. The repository does "
        "not contain personal data or credentials; deployment secrets are supplied through the environment.",
    )

    document.add_heading("3.15 Interface Documentation Protocol", level=2)
    add_body(
        document,
        "Screenshots are treated as evidence of the implemented interface, not as decoration. They should "
        "be captured at a consistent desktop viewport of 1440 × 900 or 1440 × 1000 pixels, in the light "
        "theme, using the same browser and date. Each image should retain the tab bar, the control panel, "
        "the status or run-provenance line, the legend, and the data-attribution text. Cropping out units, "
        "run identifiers, or attribution would weaken the evidence.",
    )
    add_bullets(
        document,
        [
            "Figure 4.3, Weather Maps: the Nigeria map with a rainfall layer, state boundaries, the layer controls, the forecast-step control, the legend, and the model/data attribution visible.",
            "Figure 4.4, Point Forecast: Lokoja selected, the summary metrics, the meteogram, and the Skew-T profile visible in one frame; the status line should show the model run and grid cell.",
            "Figure 4.5, Model Comparison: Lokoja coordinates, the GFS and ECMWF summary metrics, the grouped precipitation chart, the temperature lines, and several rows of the lead-hour table.",
            "Figure 4.6, Kogi Case Study: the Kogi summary metrics, the cumulative rainfall map, the outlook table, and the town table, with the screening caveat visible.",
        ],
    )
    add_body(
        document,
        "If the interface is updated after capture, the screenshots should be recaptured so that the figures "
        "match the version described in the text. Screenshot filenames should follow the figure numbers "
        "(for example, 'figure_4_3_weather_maps.png') to keep the evidence traceable.",
    )

    document.add_page_break()
    document.add_heading("CHAPTER FOUR: RESULTS AND DISCUSSION", level=1)
    document.add_heading("4.1 System Implementation", level=2)
    add_body(
        document,
        "The implemented system provides a map view, a point-forecast view with meteogram and Skew-T, a "
        "Kogi precipitation outlook, and a model comparison view. The map supports variable and step "
        "selection, a time slider, overlays, and provenance labels. The point view returns a grid-cell "
        "forecast and displays the accumulation window for precipitation. The comparison view shows GFS and "
        "ECMWF side by side, with run identifiers, initialisation times, a grouped precipitation chart, a "
        "temperature chart, and a detailed table.",
    )
    add_body(
        document,
        "The application is containerised and has been hosted at https://forecastfusion.giize.com. The "
        "deployment uses a FastAPI web service served by Uvicorn behind a Caddy reverse proxy, with a "
        "separate ingestion worker and a persistent Docker data volume, as described in Section 3.9. The "
        "hardened operational version and the comparison extension are maintained in the same repository. "
        "The comparison and case-study work described in this chapter was validated locally before any "
        "redeployment; the live instance may therefore lag the repository until the deployment step is "
        "repeated.",
    )
    add_body(
        document,
        "The frontend is deliberately server-driven for data and client-driven for rendering. This keeps "
        "the scientific logic in one place: the backend decides which run is current, how accumulation is "
        "computed, and what the valid time is. The browser focuses on layout, interaction, and export. The "
        "approach also makes it possible to test the scientific logic without a browser. Figures 4.3 to 4.6 "
        "present the four principal views described in Section 3.15.",
    )
    for caption in (
        "Figure 4.3  Weather Maps view of the ForecastFusion interface",
        "Figure 4.4  Point Forecast view with meteogram and Skew-T profile",
        "Figure 4.5  Model Comparison view for GFS and ECMWF",
        "Figure 4.6  Kogi Case Study view",
    ):
        paragraph = document.add_paragraph(f"[Insert screenshot] {caption}", style="Caption")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    document.add_heading("4.2 Data Integrity and Reproducibility", level=2)
    add_body(
        document,
        "Several safeguards were implemented. First, a complete-run marker and a completeness check prevent "
        "a partial download from being treated as current. Second, APCP selection prefers the accumulation "
        "that starts at initialisation, rather than an arbitrary shorter window. Third, ECMWF precipitation "
        "is converted to millimetres and labelled with its accumulation type. Fourth, the comparison "
        "endpoint reports model runs and initialisation times so that a user can see when the two models "
        "are not from the same cycle.",
    )
    add_body(
        document,
        "The regression suite contains 16 tests, all of which passed at the time of writing. The tests "
        "include synthetic runs with known values, missing-field cases, and case-study arithmetic. The "
        "JavaScript passed a syntax check. These checks are not a substitute for meteorological "
        "verification, but they establish that the software behaves as intended on the cases it was "
        "designed to handle.",
    )

    document.add_heading("4.3 Comparison Functionality", level=2)
    add_body(
        document,
        "The comparison endpoint was exercised against operational local data and against the case-study "
        "archive. With operational data, it returned a union of lead hours from the latest GFS and ECMWF "
        "runs and computed differences only where both models provided a value. With the case-study "
        "archive, it returned steps 24 and 48 and the expected model runs. The endpoint also handled a "
        "missing model by listing it in 'missing_models' rather than inventing values.",
    )
    add_body(
        document,
        "This behaviour matters because the two models may not publish at the same time. A comparison that "
        "silently pairs a new GFS run with an old ECMWF run can mislead users about model agreement. The "
        "interface therefore exposes the run and initialisation time and aligns by lead hour, with a caveat "
        "that the valid times can differ.",
    )

    document.add_heading("4.4 Case-Study Results", level=2)
    add_body(
        document,
        "CHIRPS shows a widespread rainfall signal over Kogi on 9 September 2025. The Kogi-grid mean is "
        "16.48 mm, with a maximum of 42.84 mm and a minimum of 4.21 mm. This confirms that the selected day "
        "contains a meaningful rainfall event rather than a dry case. The six verification towns have "
        "CHIRPS values between 13.81 mm (Idah) and 19.10 mm (Lokoja).",
    )
    add_table(
        document,
        ["Town", "CHIRPS (mm)", "GFS (mm)", "ECMWF (mm)", "GFS − CHIRPS", "ECMWF − CHIRPS"],
        [
            [
                row["town"],
                f"{float(row['observed_mm']):.2f}",
                f"{float(row['gfs_mm']):.2f}",
                f"{float(row['ecmwf_mm']):.2f}",
                f"{float(row['gfs_mm']) - float(row['observed_mm']):+.2f}",
                f"{float(row['ecmwf_mm']) - float(row['observed_mm']):+.2f}",
            ]
            for row in points
        ],
        "Table 4.1  Forecast and reference 24-hour rainfall by town (source: author's verification output)",
    )
    add_figure(
        document,
        town_figure,
        "Figure 4.1  24-hour rainfall at six Kogi towns from CHIRPS, GFS, and ECMWF (source: author's verification output)",
        6.2,
    )
    add_body(
        document,
        "GFS is close to CHIRPS at all six towns. Its largest absolute error is about 5.85 mm at Ankpa, and "
        "its bias is slightly dry. ECMWF is much wetter: every town exceeds 33 mm, and Lokoja reaches about "
        "76 mm. The ECMWF pattern is spatially coherent, but the magnitude is far above the CHIRPS "
        "reference for this event.",
    )
    add_table(
        document,
        ["Model", "n", "MAE (mm)", "RMSE (mm)", "Bias (mm)", "Correlation"],
        [
            [
                "GFS",
                str(verification["metrics"]["gfs"]["continuous"]["n"]),
                f"{verification['metrics']['gfs']['continuous']['mae']:.2f}",
                f"{verification['metrics']['gfs']['continuous']['rmse']:.2f}",
                f"{verification['metrics']['gfs']['continuous']['bias']:.2f}",
                f"{verification['metrics']['gfs']['continuous']['correlation']:.2f}",
            ],
            [
                "ECMWF",
                str(verification["metrics"]["ecmwf"]["continuous"]["n"]),
                f"{verification['metrics']['ecmwf']['continuous']['mae']:.2f}",
                f"{verification['metrics']['ecmwf']['continuous']['rmse']:.2f}",
                f"{verification['metrics']['ecmwf']['continuous']['bias']:.2f}",
                f"{verification['metrics']['ecmwf']['continuous']['correlation']:.2f}",
            ],
        ],
        "Table 4.2  Continuous verification scores (source: author's verification output)",
    )
    add_figure(
        document,
        scatter_figure,
        "Figure 4.2  Scatter plots of GFS and ECMWF against CHIRPS (source: author's verification output)",
        6.2,
    )
    add_body(
        document,
        "The continuous scores summarise the same pattern. GFS has a low MAE and RMSE, a small negative "
        "bias, and a weak correlation. The weak correlation is not necessarily a contradiction: the "
        "observed values span a narrow range, and the GFS errors are small relative to that range. ECMWF "
        "has a high correlation because both the forecast and the reference vary together across towns, but "
        "its large positive bias dominates the error scores.",
    )
    ecmwf_thresholds = verification["metrics"]["ecmwf"]["thresholds"]
    add_table(
        document,
        ["Threshold", "Model", "Hits", "Misses", "False alarms", "POD", "FAR", "CSI"],
        [
            [
                "25 mm",
                "GFS",
                "0",
                "0",
                "0",
                "undefined",
                "undefined",
                "undefined",
            ],
            [
                "25 mm",
                "ECMWF",
                "0",
                "0",
                "6",
                "undefined",
                "1.00",
                "0.00",
            ],
            [
                "50 mm",
                "GFS",
                "0",
                "0",
                "0",
                "undefined",
                "undefined",
                "undefined",
            ],
            [
                "50 mm",
                "ECMWF",
                "0",
                "0",
                "2",
                "undefined",
                "1.00",
                "0.00",
            ],
        ],
        "Table 4.3  Threshold contingency scores for the higher rainfall thresholds (source: author's verification output)",
    )
    add_body(
        document,
        "At the 1 mm and 10 mm thresholds, both models detect all six events because all forecasts and all "
        "CHIRPS values exceed those thresholds. This is not evidence of discriminating skill; it reflects "
        "the limited sample. At 25 mm, CHIRPS has no events, GFS has no false alarms, and ECMWF produces six "
        "false alarms. At 50 mm, ECMWF produces two false alarms. The threshold results therefore reinforce "
        "the wet-bias finding rather than establishing general detection skill.",
    )

    document.add_heading("4.5 Discussion", level=2)
    add_body(
        document,
        "For this event and sample, GFS reproduced the CHIRPS 24-hour totals more closely than ECMWF. This "
        "does not establish that GFS is generally better over Nigeria. A single day, six towns, and a "
        "gridded reference cannot support a climatological ranking. The result is nevertheless useful "
        "because it shows that a large difference between two respected models can occur for a convective "
        "rainfall event, and that the difference is large enough to matter for interpretation. This "
        "event-dependence is consistent with Nigerian verification studies, which have reported "
        "underestimation, displacement, and timing errors that vary by case and model configuration "
        "(Agogbuo et al., 2017; Gbode et al., 2023; Olaniyan et al., 2018).",
    )
    add_body(
        document,
        "Several explanations are possible for the ECMWF wet bias. Convective precipitation is sensitive to "
        "the model's convection scheme, grid resolution, and initial moisture distribution, and displacement "
        "of organised systems has been documented over Nigeria (Gbode et al., 2023). A small "
        "displacement of an organised system can produce large point differences. The CHIRPS rnl product is "
        "also a disaggregated estimate (Funk et al., 2015) and may smooth or redistribute rainfall relative to a model grid. "
        "Finally, the comparison uses a single forecast cycle; a different cycle or lead time could produce "
        "a different result. These possibilities should be tested with a larger sample before drawing "
        "operational conclusions.",
    )
    add_body(
        document,
        "The GFS result also has caveats. Its correlation is weak, and its Kogi-grid maximum (111.56 mm) is "
        "much higher than the CHIRPS maximum (42.84 mm), even though the town values are close. This "
        "indicates that the grid contains localized heavy amounts that are not represented in the reference "
        "or are displaced relative to it. A point comparison can therefore look good while the spatial "
        "pattern remains imperfect. Future work should evaluate spatial fields and multiple thresholds, not "
        "only town averages.",
    )
    add_body(
        document,
        "The system results and the verification results answer different questions. The system results show "
        "that the data can be acquired, decoded, labelled, and compared reproducibly. The case study shows "
        "how the resulting forecasts behave against one reference. Neither result is sufficient for an "
        "operational warning service. Together, they provide a foundation for a larger verification study "
        "and a transparent teaching tool.",
    )

    document.add_heading("4.6 Limitations", level=2)
    add_bullets(
        document,
        [
            "The case study covers one event, one forecast cycle, and six towns; it is not a climatological verification.",
            "CHIRPS is a gridded satellite–station–reanalysis product, not a rain-gauge observation; its daily values have their own errors.",
            "Nearest-cell sampling represents a grid box, not a town or station, and does not resolve local terrain effects.",
            "Only precipitation was archived for the case study, so temperature, wind, and vertical structure were not verified for the event.",
            "The comparison aligns by lead hour, which means the two models can refer to different valid times.",
            "The operational live deployment may lag the repository; the comparison extension was validated locally before redeployment.",
            "The study does not include an ensemble or probabilistic assessment, and it does not evaluate sub-daily rainfall timing.",
        ],
    )

    document.add_heading("4.7 Summary of Results", level=2)
    add_body(
        document,
        "A working ForecastFusion prototype was implemented with provenance-aware GFS and ECMWF data, "
        "point forecasts, profiles, and a lead-hour-aligned comparison. The 9 September 2025 case study "
        "produced a clear rainfall signal in CHIRPS. GFS was closer to CHIRPS in this sample, while ECMWF "
        "showed a strong wet bias. The result is exploratory and should be extended before being used for "
        "operational guidance.",
    )

    document.add_page_break()
    document.add_heading("CHAPTER FIVE: SUMMARY, CONCLUSION AND RECOMMENDATIONS", level=1)
    document.add_heading("5.1 Summary", level=2)
    add_body(
        document,
        "This study developed a numerical weather prediction visualisation and point forecast system for "
        "Nigeria using GFS and ECMWF HRES, and evaluated a 24-hour rainfall case study for Kogi State. The "
        "system acquires open data, decodes and crops fields, preserves accumulation and run provenance, "
        "and serves maps, point forecasts, meteograms, Skew-T profiles, a Kogi outlook, and a model "
        "comparison. A completeness check and regression tests protect the data pipeline.",
    )
    add_body(
        document,
        "The case study used the 00 UTC 8 September 2025 runs and CHIRPS v3.0 daily final rnl for 9 "
        "September 2025. GFS had a mean absolute error of 2.22 mm and a small dry bias, while ECMWF had a "
        "mean absolute error of 32.38 mm and a large wet bias. The result is specific to the event and "
        "sample, but it demonstrates the value of explicit accumulation handling and transparent model "
        "comparison.",
    )

    document.add_heading("5.2 Conclusion", level=2)
    add_body(
        document,
        "Open NWP data can be integrated into a useful Nigeria-focused visualisation and point forecast "
        "system, provided that the engineering details are treated as part of the science. Run pinning, "
        "accumulation provenance, unit conversion, missing-data handling, and lead-hour alignment are not "
        "cosmetic features; they determine whether a displayed value is meaningful. The case study shows "
        "that two global models can differ substantially for a single convective event, and that a small "
        "verification sample should be interpreted cautiously.",
    )
    add_body(
        document,
        "The project therefore meets its aim at the prototype and methodological level. It does not "
        "establish a general ranking of GFS and ECMWF over Nigeria, and it does not replace official "
        "forecasting or warning services. It provides a reproducible foundation for a larger evaluation and "
        "a practical tool for teaching and exploratory analysis.",
    )

    document.add_heading("5.3 Recommendations", level=2)
    add_bullets(
        document,
        [
            "Extend the verification to multiple rainfall events, seasons, and years before making general claims about model skill.",
            "Acquire quality-controlled rain-gauge observations for Kogi and other states and compare them with both models and CHIRPS.",
            "Evaluate spatial fields and object-based rainfall features, not only town values, to detect displacement and intensity errors.",
            "Archive all variables needed for the case study, including temperature, wind, and moisture, so that thermodynamic and dynamic processes can be examined.",
            "Add ensemble or probabilistic products to communicate forecast uncertainty.",
            "Automate scheduled ingestion, completeness checks, and deployment so that the live system always matches the validated repository.",
            "Document the school-specific formatting, citation style, and word-count requirements before final submission.",
        ],
    )

    document.add_heading("5.4 Contributions of the Study", level=2)
    add_bullets(
        document,
        [
            "A reproducible, open-data pipeline for GFS and ECMWF over Nigeria with explicit accumulation and run metadata.",
            "A web-based visualisation and point-forecast prototype that combines maps, meteograms, Skew-T profiles, and model comparison.",
            "A transparent case-study workflow that computes 24-hour totals as P(t₀ + 48 h) − P(t₀ + 24 h) and verifies them against CHIRPS.",
            "A preliminary, honestly bounded comparison of GFS and ECMWF rainfall for 9 September 2025 over Kogi State.",
        ],
    )

    document.add_heading("5.5 Suggestions for Further Research", level=2)
    add_body(
        document,
        "Further work should evaluate a multi-year archive, use station data where available, and test "
        "whether the wet bias found here persists across cycles and lead times. A spatial verification "
        "framework, such as neighbourhood-based scores, would be more appropriate than point scores for "
        "convective rainfall. Probabilistic verification of ensemble members, if added, would provide a more "
        "complete picture of forecast uncertainty. Finally, user studies could assess whether the interface "
        "actually improves interpretation among students, forecasters, and extension officers.",
    )

    document.add_page_break()
    document.add_heading("REFERENCES", level=1)
    references = [
        "Agogbuo, C. N., Nwagbara, M. O., Bekele, E., & Olusegun, A. (2017). Evaluation of selected numerical weather prediction models for a case of widespread rainfall over central and southern Nigeria. Open Access Journal of Toxicology, 1(4), 555569. https://doi.org/10.19080/OAJT.2017.01.555569",
        "Ayanlade, A., Radeny, M., & Morton, J. F. (2016). Comparing smallholder farmers' perception of climate change with meteorological data: A case study from southwestern Nigeria. Weather and Climate Extremes, 15, 24–33. https://doi.org/10.1016/j.wace.2016.12.001",
        "Bauer, P., Thorpe, A., & Brunet, G. (2015). The quiet revolution of numerical weather prediction. Nature, 525(7567), 47–55. https://doi.org/10.1038/nature14956",
        "Caddy. (n.d.). Caddy documentation (Version 2). https://caddyserver.com/docs/",
        "Docker Inc. (n.d.). Docker Compose overview. https://docs.docker.com/compose/",
        "ECMWF. (n.d.-a). IFS documentation. https://www.ecmwf.int/en/publications/ifs-documentation",
        "ECMWF. (n.d.-b). ECMWF open data [Data set]. https://data.ecmwf.int/",
        "Encode OSS Ltd. (n.d.). Uvicorn documentation. https://www.uvicorn.org/",
        "Funk, C., Peterson, P., Landsfeld, M., Pedreros, D., Verdin, J., Shukla, S., Husak, G., Rowland, J., Harrison, L., Hoell, A., & Michaelsen, J. (2015). The climate hazards infrared precipitation with stations—a new environmental record for monitoring extremes. Scientific Data, 2, 150066. https://doi.org/10.1038/sdata.2015.66",
        "Gbode, I. E., Ajayi, V. O., Adefisan, E. A., Okogbue, E. C., Cafaro, C., Olaniyan, E. A., Ogungbenro, S. B., Oluleye, A., Lawal, K. A., Omotosho, J. A., & Stein, T. (2023). Verification of multiresolution model forecasts of heavy rainfall events from 23 to 26 August 2017 over Nigeria. Meteorological Applications, 30(4), e2135. https://doi.org/10.1002/met.2135",
        "Hersbach, H., Bell, B., Berrisford, P., Hirahara, S., Horányi, A., Muñoz-Sabater, J., Nicolas, J., Peubey, C., Radu, R., Schepers, D., Simmons, A., Soci, C., Abdalla, S., Abellan, X., Balsamo, G., Bechtold, P., Biavati, G., Bidlot, J., Bonavita, M., ... Thépaut, J.-N. (2020). The ERA5 global reanalysis. Quarterly Journal of the Royal Meteorological Society, 146(730), 1999–2049. https://doi.org/10.1002/qj.3803",
        "Hoyer, S., & Hamman, J. (2017). xarray: N-D labeled arrays and datasets in Python. Journal of Open Research Software, 5(1), 10. https://doi.org/10.5334/jors.148",
        "Jolliffe, I. T., & Stephenson, D. B. (Eds.). (2012). Forecast verification: A practitioner's guide in atmospheric science (2nd ed.). Wiley-Blackwell.",
        "Kalnay, E. (2003). Atmospheric modeling, data assimilation and predictability. Cambridge University Press.",
        "Lorenz, E. N. (1963). Deterministic nonperiodic flow. Journal of the Atmospheric Sciences, 20(2), 130–141. https://doi.org/10.1175/1520-0469(1963)020<0130:DNF>2.0.CO;2",
        "Nigerian Meteorological Agency. (n.d.). Weather forecasting services. https://nimet.gov.ng/directorate_details?id=1",
        "NOAA National Centers for Environmental Prediction. (n.d.). Global Forecast System (GFS) [Data set]. National Oceanic and Atmospheric Administration. https://www.nco.ncep.noaa.gov/pmb/products/gfs/",
        "Odekunle, T. O., & Adejuwon, S. A. (2007). Assessing changes in the rainfall regime in Nigeria between 1961 and 2004. GeoJournal, 70(2), 145–159. https://doi.org/10.1007/s10708-008-9121-4",
        "Ogungbenro, S. B., & Morakinyo, T. E. (2014). Rainfall distribution and change detection across climatic zones in Nigeria. Weather and Climate Extremes, 5–6, 1–6. https://doi.org/10.1016/j.wace.2014.10.002",
        "Oguntunde, P. G., Abiodun, B. J., & Lischeid, G. (2011). Rainfall trends in Nigeria, 1901–2000. Journal of Hydrology, 411(3–4), 207–218. https://doi.org/10.1016/j.jhydrol.2011.09.037",
        "Olaniyan, E., Adefisan, E. A., Oni, F., Afiesimama, E., Balogun, A. A., & Lawal, K. A. (2018). Evaluation of the ECMWF sub-seasonal to seasonal precipitation forecasts during the peak of West Africa monsoon in Nigeria. Frontiers in Environmental Science, 6, 4. https://doi.org/10.3389/fenvs.2018.00004",
        "OpenStreetMap contributors. (n.d.). Copyright and license. https://www.openstreetmap.org/copyright",
        "Ramírez, S. (n.d.). FastAPI documentation. https://fastapi.tiangolo.com/",
        "University of California, Santa Barbara, Climate Hazards Center. (n.d.). CHIRPS: Climate Hazards Center InfraRed Precipitation with Station data. https://www.chc.ucsb.edu/data/chirps",
        "Wilks, D. S. (2019). Statistical methods in the atmospheric sciences (4th ed.). Elsevier.",
    ]
    for reference in references:
        paragraph = document.add_paragraph(reference)
        paragraph.paragraph_format.left_indent = Cm(1.25)
        paragraph.paragraph_format.first_line_indent = Cm(-1.25)
        paragraph.paragraph_format.space_after = Pt(8)
        paragraph.paragraph_format.line_spacing = 1.15

    document.add_page_break()
    document.add_heading("APPENDIX A: REPRODUCIBILITY NOTES", level=1)
    add_body(
        document,
        "The following commands reproduce the main checks and the case-study workflow. They assume that the "
        "project virtual environment is available and that the required packages are installed.",
    )
    for command in (
        "python -m unittest discover -s tests -v",
        "node --check static/js/app.js",
        "python scripts/prepare_case_study.py --init 2025090800 --event 20250909 --precip-only --source google",
        "python scripts/download_chirps.py --date 20250909",
        "python scripts/verify_case_study.py --case-dir data/case_studies/20250909 --event 20250909 --init 2025090800",
    ):
        paragraph = document.add_paragraph(command)
        paragraph.style = document.styles["Normal"]
        paragraph.runs[0].font.name = "Consolas"
        paragraph.runs[0].font.size = Pt(9)
        paragraph.paragraph_format.left_indent = Cm(0.5)

    document.add_heading("APPENDIX B: CASE-STUDY DATA TABLE", level=1)
    add_table(
        document,
        ["Town", "Latitude", "Longitude", "CHIRPS (mm)", "GFS (mm)", "ECMWF (mm)"],
        [
            [
                row["town"],
                f"{float(row['lat']):.2f}",
                f"{float(row['lon']):.2f}",
                f"{float(row['observed_mm']):.2f}",
                f"{float(row['gfs_mm']):.2f}",
                f"{float(row['ecmwf_mm']):.2f}",
            ]
            for row in points
        ],
        "Table B.1  Case-study verification values",
    )
    add_body(
        document,
        "Source: GFS 0.25° and ECMWF HRES 0.25° 00 UTC 8 September 2025 forecasts, verified against CHIRPS "
        "v3.0 daily final rnl for 9 September 2025. Forecast totals are P(t₀ + 48 h) − P(t₀ + 24 h).",
    )

    document.add_heading("APPENDIX C: NOTES FOR FINAL SUBMISSION", level=1)
    add_bullets(
        document,
        [
            "Replace all bracketed placeholders on the title, declaration, and certification pages.",
            "Confirm the department, degree, and university formatting requirements.",
            "Update the table of contents in Word (References > Update Table) before printing.",
            "Insert the four interface screenshots as Figures 4.3–4.6 using the capture protocol in Section 3.15; replace each placeholder caption with the image and keep the caption below it.",
            "Check that the final reference list matches the citation style required by the department.",
            "Do not describe the preliminary six-town case study as a general model ranking.",
            "Verify that the live deployment described in Section 3.9 matches the version shown in the screenshots.",
        ],
    )

    output = DOCS / "ForecastFusion_Research_Draft.docx"
    document.save(output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
