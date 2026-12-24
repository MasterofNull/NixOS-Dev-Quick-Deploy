{
  lib,
  pkgs,
  config,
  osConfig ? {},
  ...
}:
# ---------------------------------------------------------------------------
# COSMIC admin/dev/monitor launcher (Omarchy-style) — `sysmenu`, bound to
# Super+Alt+Space through cosmic-manager. The menu only launches tools and
# copies commands; it never runs sudo (rebuilds stay an owner act).
# ---------------------------------------------------------------------------
let
  mySys = lib.attrByPath ["mySystem"] {} osConfig;
  repoPath = lib.attrByPath ["mcpServers" "repoPath"] "${config.home.homeDirectory}/Documents/NixOS-Dev-Quick-Deploy" mySys;
  flakeAttr = "${lib.attrByPath ["hostName"] "nixos" mySys}-${lib.attrByPath ["profile"] "ai-dev" mySys}";
  cc = lib.attrByPath ["monitoring" "commandCenter"] {} mySys;
  # A wildcard bind address is not a browsable host.
  dashHost =
    if (cc.bindAddress or "127.0.0.1") == "0.0.0.0"
    then "127.0.0.1"
    else cc.bindAddress or "127.0.0.1";
  dashboardUrl = "http://${dashHost}:${toString (cc.frontendPort or 8888)}";
  rebuildCmd = "cd ${repoPath} && scripts/governance/check-deploy-source.sh && scripts/governance/pre-rebuild-preflight.sh && sudo nixos-rebuild switch --flake .#${flakeAttr}";

  sysmenu = pkgs.writeShellApplication {
    name = "sysmenu";
    runtimeInputs = [pkgs.fuzzel pkgs.wl-clipboard pkgs.xdg-utils pkgs.util-linux pkgs.coreutils];
    text = ''
      # cosmic-term runs everything after -e as the program; setsid detaches it
      # from the menu process.
      menu() { fuzzel --dmenu --prompt "$1 > " || true; }

      term() { setsid -f cosmic-term -e "$@" >/dev/null 2>&1; }

      # Keep the terminal open after one-shot commands.
      term_hold() {
        term bash -c '"$@"; printf "\n[enter to close] "; read -r _' _ "$@"
      }

      confirm() {
        [ "$(printf 'No\nYes\n' | menu "$1")" = "Yes" ]
      }

      monitor_menu() {
        case "$(printf '%s\n' btop amdgpu_top nvtop systemctl-tui "journalctl warnings" bandwhich sniffnet trippy Back | menu Monitor)" in
          btop) term btop ;;
          amdgpu_top) term amdgpu_top ;;
          nvtop) term nvtop ;;
          systemctl-tui) term systemctl-tui ;;
          "journalctl warnings") term journalctl -f -p warning ;;
          bandwhich) term bandwhich ;;
          sniffnet) setsid -f sniffnet >/dev/null 2>&1 ;;
          trippy)
            host="$(fuzzel --dmenu --lines 0 --prompt 'trippy host > ' </dev/null || true)"
            if [ -n "$host" ]; then term trip "$host"; fi
            ;;
          Back) top_menu ;;
        esac
      }

      network_menu() {
        case "$(printf '%s\n' nmtui bluetui Back | menu Network)" in
          nmtui) term nmtui ;;
          bluetui) term bluetui ;;
          Back) top_menu ;;
        esac
      }

      system_menu() {
        case "$(printf '%s\n' wiremix "firmware updates" Lock Suspend Reboot "Power off" Back | menu System)" in
          wiremix) term wiremix ;;
          "firmware updates") term_hold fwupdmgr get-updates ;;
          Lock) loginctl lock-session ;;
          Suspend) systemctl suspend ;;
          Reboot) if confirm "Reboot?"; then systemctl reboot; fi ;;
          "Power off") if confirm "Power off?"; then systemctl poweroff; fi ;;
          Back) top_menu ;;
        esac
      }

      admin_menu() {
        case "$(printf '%s\n' "stack health (aq-qa 0)" "stack report (aq-report)" "ops dashboard (aq-tui-dashboard)" "process view (aq-top)" "copy rebuild command" Back | menu Admin)" in
          "stack health (aq-qa 0)") term_hold aq-qa 0 ;;
          "stack report (aq-report)") term_hold aq-report ;;
          "ops dashboard (aq-tui-dashboard)") term aq-tui-dashboard ;;
          "process view (aq-top)") term aq-top ;;
          "copy rebuild command")
            printf '%s' ${lib.escapeShellArg rebuildCmd} | wl-copy
            ;;
          Back) top_menu ;;
        esac
      }

      dev_menu() {
        case "$(printf '%s\n' "open dashboard" Back | menu Dev)" in
          "open dashboard") xdg-open ${lib.escapeShellArg dashboardUrl} ;;
          Back) top_menu ;;
        esac
      }

      top_menu() {
        case "$(printf '%s\n' Admin Dev Monitor Network System | menu sysmenu)" in
          Admin) admin_menu ;;
          Dev) dev_menu ;;
          Monitor) monitor_menu ;;
          Network) network_menu ;;
          System) system_menu ;;
        esac
      }

      top_menu
    '';
  };
in {
  home.packages = [sysmenu];

  # Replaces nothing built in: COSMIC's own defaults are not part of the
  # "custom" shortcut map this option writes.
  wayland.desktopManager.cosmic.shortcuts = [
    {
      description = {
        __type = "optional";
        value = "System menu";
      };
      key = "Super+Alt+space";
      action = {
        __type = "enum";
        variant = "Spawn";
        value = ["sysmenu"];
      };
    }
  ];
}
