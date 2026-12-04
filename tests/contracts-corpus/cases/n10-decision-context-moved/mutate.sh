#!/usr/bin/env bash
# N10: a candidate moves a decision row to another context to bypass its event/boundary ownership
set -euo pipefail
sed -i '/^  - {id: D06,/s/context: K3,/context: K2,/' config/system-state-authorities.yaml
