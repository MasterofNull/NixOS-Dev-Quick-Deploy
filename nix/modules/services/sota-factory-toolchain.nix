{
  config,
  lib,
  pkgs,
  ...
}: {
  options.mySystem.aiStack.factoryToolchain.enable =
    lib.mkEnableOption
    "the factory toolchain"
    // {
      default = config.mySystem.roles.aiStack.enable;
      defaultText = lib.literalExpression "config.mySystem.roles.aiStack.enable";
    };

  config = lib.mkIf config.mySystem.aiStack.factoryToolchain.enable {
    environment.systemPackages = with pkgs; [
      # Static/Taint/CI Sieves
      semgrep
      gitleaks
      actionlint
      zizmor
      statix
      deadnix
      shellcheck
      shfmt
      typos
      lychee
      open-policy-agent
      conftest
      pinact
      # jscpd is absent from pinned nixpkgs 26.11. Follow up in nix/pins/.

      # Supply-Chain/SBOM/Diff
      osv-scanner
      syft
      grype
      diffoscope
      nvd
      sbomnix
      vulnix

      # Rust/Test Runners
      cargo-nextest
      cargo-audit
      cargo-deny
      just
      watchexec

      # Ops/Upkeep
      nvfetcher
      nix-update
      gatus
      vector

      # Wave 5a — Larger SOTA Upstream Ecosystems (Parity-First Offload)
      warp-terminal
      temporal-cli
      nats-server
      litellm
      promptfoo
      renovate

      # Wave 5a — Layer 12 Formal Verification Tooling
      z3
      lean4
      tlaplus
    ];
  };
}
