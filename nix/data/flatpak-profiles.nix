let
  core = [
    "com.github.tchx84.Flatseal"
    "org.gnome.FileRoller"
    "net.nokyan.Resources"
    "com.bitwarden.desktop"
    "com.google.Chrome"
    "org.mozilla.firefox"
    "org.videolan.VLC"
    "io.mpv.Mpv"
    "com.obsproject.Studio"
    "md.obsidian.Obsidian"
    "org.sqlitebrowser.sqlitebrowser"
    "com.jgraph.drawio.desktop"
    "com.prusa3d.PrusaSlicer"
    "org.blender.Blender"
    "org.freecad.FreeCAD"
    "org.openscad.OpenSCAD"
    "org.kicad.KiCad"
    # Deduplicated: virt-manager is declared natively in NixOS virtualization role.
    "org.gnome.Boxes"
    "org.prismlauncher.PrismLauncher"
  ];

  aiWorkstation =
    core
    ++ [
      # Keep GPT4All declarative without gating system closure builds on nixpkgs
      # C++/Qt build health.
      "io.gpt4all.gpt4all"
      # Deduplicated: JupyterLab is declared natively in NixOS/Home Manager.
      "com.getpostman.Postman"
      "rest.insomnia.Insomnia"
      "io.dbeaver.DBeaverCommunity"
      "io.github.shiftey.Desktop"
      "com.tradingview.tradingview"
      "com.ultimaker.cura"
    ];

  gaming =
    core
    ++ [
      # Native NixOS programs.steam.enable is used instead of Flatpak Steam
      "net.lutris.Lutris"
      "com.heroicgameslauncher.hgl"
      "com.usebottles.bottles"
      "org.libretro.RetroArch"
      "net.pcsx2.PCSX2"
      "org.DolphinEmu.dolphin-emu"
      "net.rpcs3.RPCS3"
      "io.github.ryubing.Ryujinx"
      "com.discordapp.Discord"
      "page.kramo.Cartridges"
    ];

  minimal = [
    "org.mozilla.firefox"
    "com.google.Chrome"
    "md.obsidian.Obsidian"
    "com.github.tchx84.Flatseal"
    "com.obsproject.Studio"
  ];
in {
  inherit core gaming minimal;
  ai_workstation = aiWorkstation;
}
