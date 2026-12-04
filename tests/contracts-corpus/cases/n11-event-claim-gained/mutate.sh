#!/usr/bin/env bash
# N11: a candidate adds an events[] claim to an existing decision row
set -euo pipefail
sed -i '/^  - {id: D06,/s/tag: OV,/tag: OV, events: [span.hijack],/' config/system-state-authorities.yaml
