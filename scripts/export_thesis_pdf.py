#!/usr/bin/env python3
"""Create a print-friendly HTML and PDF from the thesis DOCX draft."""

from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path

import mammoth

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DOCX = PROJECT_ROOT / "docs" / "ForecastFusion_Research_Draft.docx"
HTML = PROJECT_ROOT / "docs" / "ForecastFusion_Research_Draft.html"
PDF = PROJECT_ROOT / "docs" / "ForecastFusion_Research_Draft.pdf"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

STYLE_MAP = """
p[style-name='Title'] => h1.title:fresh
p[style-name='Heading 1'] => h1:fresh
p[style-name='Heading 2'] => h2:fresh
p[style-name='Heading 3'] => h3:fresh
p[style-name='Caption'] => p.caption:fresh
"""

CSS = """
@page { size: A4; margin: 20mm 22mm 20mm 22mm; }
body {
  font-family: "Times New Roman", Times, serif;
  font-size: 12pt;
  line-height: 1.5;
  color: #111;
  margin: 0 auto;
  max-width: 170mm;
}
h1.title { font-size: 18pt; text-align: center; margin-top: 55mm; }
h1 {
  font-size: 14pt;
  page-break-before: always;
  margin: 0 0 10pt 0;
}
h1:first-of-type { page-break-before: auto; }
h2 { font-size: 12pt; margin: 14pt 0 6pt 0; }
h3 { font-size: 12pt; font-style: italic; margin: 10pt 0 4pt 0; }
p { margin: 0 0 6pt 0; text-align: justify; }
p.caption { font-size: 10pt; font-style: italic; text-align: center; }
ul, ol { margin-top: 0; }
li { margin-bottom: 3pt; }
table {
  width: 100%;
  border-collapse: collapse;
  margin: 8pt 0 14pt 0;
  font-size: 9pt;
  page-break-inside: avoid;
}
th, td { border: 1px solid #666; padding: 4pt; vertical-align: top; }
th { background: #d9e2f3; font-weight: bold; text-align: center; }
td { text-align: center; }
img { max-width: 100%; display: block; margin: 8pt auto; }
a { color: #111; text-decoration: none; }
"""


TOC_FALLBACK = """
<ul>
<li>Declaration</li>
<li>Certification</li>
<li>Dedication</li>
<li>Acknowledgements</li>
<li>Abstract</li>
<li>List of Figures</li>
<li>List of Tables</li>
<li>Chapter One: Introduction</li>
<li>Chapter Two: Literature Review</li>
<li>Chapter Three: Methodology</li>
<li>Chapter Four: Results and Discussion</li>
<li>Chapter Five: Summary, Conclusion and Recommendations</li>
<li>References</li>
<li>Appendix A: Reproducibility Notes</li>
<li>Appendix B: Case-Study Data Table</li>
<li>Appendix C: Notes for Final Submission</li>
</ul>
"""


def main() -> int:
    with DOCX.open("rb") as handle:
        result = mammoth.convert_to_html(handle, style_map=STYLE_MAP)
    rendered = result.value.replace(
        "<p>Right-click and choose Update Field to build the table of contents.</p>",
        TOC_FALLBACK,
    )
    html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>ForecastFusion Research Draft</title><style>{CSS}</style></head><body>"
        f"{rendered}</body></html>"
    )
    HTML.write_text(html, encoding="utf-8")
    browser = EDGE if EDGE.exists() else CHROME
    if not browser.exists():
        print(f"HTML written to {HTML}; Chrome/Edge was not found")
        return 0
    if PDF.exists():
        PDF.unlink()
    profile = tempfile.mkdtemp(prefix="browser-thesis-")
    command = (
        f"& '{browser}' --headless=new --disable-gpu --no-pdf-header-footer "
        f"--allow-file-access-from-files --user-data-dir='{profile}' "
        f"--print-to-pdf='{PDF}' '{HTML.as_uri()}'"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        check=True,
        timeout=180,
    )
    for _ in range(40):
        if PDF.exists() and PDF.stat().st_size > 10_000:
            break
        time.sleep(0.5)
    if not PDF.exists():
        raise RuntimeError("Chrome did not produce the PDF")
    print(PDF)
    print(HTML)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
