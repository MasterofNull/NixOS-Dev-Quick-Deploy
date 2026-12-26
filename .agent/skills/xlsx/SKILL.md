---
name: xlsx
description: Import tabular data, edit workbooks and recalculate formulas on NixOS.
license: AGPL-3.0-or-later
---

Ouros · Copyright 2026 MasterofNull

# Workbook production

```sh
nix-shell -p python3Packages.openpyxl python3Packages.pandas libreoffice --run 'python3 -c "import openpyxl, pandas; print(openpyxl.__version__, pandas.__version__)"'
```

Read CSV with the standard csv module using newline="" and an explicit encoding. For joins use pandas.read_csv with string types for identifiers and validate the join cardinality. Compare row counts and totals before exporting. Store untrusted strings as literal text, especially values beginning with an equals sign.

Use openpyxl.load_workbook with data_only=False to preserve formulas. Set number formats explicitly and save a working copy. openpyxl writes formulas without evaluating them. Recalculate into a fresh directory.

```sh
proof=$(mktemp -d)
libreoffice -env:UserInstallation="file://$proof/profile" --headless --convert-to xlsx --outdir "$proof" working.xlsx
```

Confirm the output exists. Open it twice with openpyxl, once for formulas and once with data_only=True for cached results. Check for error cells and missing results. Independently calculate a sample total and compare it with the cache. Review external links and formatting before delivery.
