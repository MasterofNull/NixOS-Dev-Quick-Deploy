---
name: pdf
description: Extract, assemble and inspect PDF documents on NixOS.
license: AGPL-3.0-or-later
---

Ouros · Copyright 2026 MasterofNull

# PDF production

Start a disposable shell with the tools needed for the job.

```sh
nix-shell -p qpdf poppler-utils 'python3Packages.pypdf' 'python3Packages.pdfplumber' 'python3Packages.reportlab' 'python3Packages.weasyprint' --run 'qpdf --check input.pdf && pdftotext -layout input.pdf text.txt'
```

For a quick text check use `nix shell nixpkgs#poppler-utils -c pdftotext input.pdf -`.
Use pdfplumber's `page.extract_tables()` and compare column boundaries against the page. Empty text on a scanned page calls for visual inspection. For page selection use pypdf's PdfReader and PdfWriter.add_page with zero-based indices. Save to a new file and check whether bookmarks and form fields survived.

Generate flowing reports with `weasyprint report.html output.pdf` using local assets and explicit print margins. For fixed coordinates use ReportLab Canvas with points measured from the lower left. Run `qpdf --check output.pdf` and `pdftoppm -png -scale-to 1200 output.pdf proof`. Review each proof for clipped labels and missing glyphs.
