---
name: pptx
description: Build editable slide decks and verify their rendering on NixOS.
license: AGPL-3.0-or-later
---

Ouros · Copyright 2026 MasterofNull

# Slide production

```sh
nix-shell -p python3Packages.python-pptx pandoc libreoffice poppler-utils --run 'pandoc outline.md -t pptx --slide-level=2 -o deck.pptx'
```

Use level-two headings for slide titles and keep each slide focused on one claim. For precise placement, load the deck with python-pptx's Presentation, inspect slide dimensions and use Inches for shape geometry. Match placeholders by type and preserve the template's layouts. Save a separate revision.

Render in a fresh directory with a private LibreOffice profile.

```sh
proof=$(mktemp -d)
libreoffice -env:UserInstallation="file://$proof/profile" --headless --convert-to pdf --outdir "$proof" deck.pptx
pdftoppm -png -scale-to 1280 "$proof/deck.pdf" "$proof/slide"
```

Compare the rendered page count with the intended slide count. Check every slide for font substitution, overlapping objects and unreadable chart labels. Correct the source and repeat.
