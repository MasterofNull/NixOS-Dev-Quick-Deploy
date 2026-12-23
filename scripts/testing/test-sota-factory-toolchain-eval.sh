#!/usr/bin/env bash
# Verify the factory toolchain module parses and defaults on for hyperd-ai-dev.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
nix-instantiate --parse nix/modules/services/sota-factory-toolchain.nix >/dev/null
enabled=$(nix eval --json .#nixosConfigurations.hyperd-ai-dev.config.mySystem.aiStack.factoryToolchain.enable)
if [[ "$enabled" != true ]]; then
  printf 'Expected the factory toolchain to be enabled on hyperd-ai-dev, got %s\n' "$enabled" >&2
  exit 1
fi
printf 'Factory toolchain parses and is enabled on hyperd-ai-dev.\n'
