# Example only. Replace values with the output of scripts/deploy/aq-hw-profile --nix.
{...}: {
  mySystem = {
    hardware = {
      cpuVendor = "amd";
      gpuVendor = "amd";
      systemRamGb = 16;
    };
    roles = {
      desktop.enable = true;
      server.enable = false;
      aiStack.enable = true;
    };
  };
}
