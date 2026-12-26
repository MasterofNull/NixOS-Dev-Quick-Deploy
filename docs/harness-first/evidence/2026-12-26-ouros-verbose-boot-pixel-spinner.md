# Ouros verbose boot and pixel spinner

The branding and mobile modules omit quiet and splash. Branding defaults Plymouth to false, sets console log level 5 by default and enables both initrd and systemd status output. This leaves tty1 startup and shutdown streams unobscured by Plymouth under these defaults. Opting into Plymouth selects ourosPlymouthTheme with light grey messages. Without splash, Plymouth normally uses text details. Live boot and shutdown remain unverified.

The generator wraps the rotation angle before computing scale shading. ouros-spinner --pixel loads all 16 regenerated Ouroboros frames from installed assets or the repository and draws eight truecolor half-block rows. The default spinner stays compact.

```text
$ python3 scripts/testing/test-ouros-boot-branding.py
...
----------------------------------------------------------------------
Ran 3 tests in 0.032s

OK
$ python3 -m py_compile scripts/system/generate-ouros-pixel-spinner.py scripts/system/ouros-spinner scripts/testing/test-ouros-boot-branding.py
```

Compilation exited successfully.
