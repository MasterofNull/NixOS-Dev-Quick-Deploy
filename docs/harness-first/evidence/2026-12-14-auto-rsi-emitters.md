# Automatic RSI emission and Help Center port reuse

## Pre-fix reproduction

At origin/main commit `c828e442e5068baf6e2f68bbe8d2eb5ec514f4c6`, the CLI exited with an uncaught bind error while a temporary HTTP server served the requested port.

```sh
T=$(mktemp -d /tmp/rsi-proof-XXXXXXXX)
git show origin/main:scripts/ai/aq-help-center > "$T/aq-help-center"
cat > "$T/reproduce.py" <<'PYTHON'
import http.server
import pathlib
import subprocess
import sys
import threading

with http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    result = subprocess.run([sys.executable, str(pathlib.Path(__file__).with_name("aq-help-center")),
                             "--port", str(server.server_port), "--no-open"], check=False)
    sys.exit(result.returncode)
PYTHON
python3 "$T/reproduce.py" > "$T/before" 2>&1
cat "$T/before"
```

```text
Traceback (most recent call last):
  File "/tmp/rsi-proof-iMqXFeqo/aq-help-center", line 507, in <module>
    sys.exit(main())
             ~~~~^^
  File "/tmp/rsi-proof-iMqXFeqo/aq-help-center", line 502, in main
    run_server(port=args.port, open_browser=not args.no_open)
    ~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/tmp/rsi-proof-iMqXFeqo/aq-help-center", line 461, in run_server
    server = socketserver.TCPServer(("127.0.0.1", port), HelpHandler)
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/socketserver.py", line 457, in __init__
    self.server_bind()
    ~~~~~~~~~~~~~~~~^^
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/socketserver.py", line 478, in server_bind
    self.socket.bind(self.server_address)
    ~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^
OSError: [Errno 98] Address already in use
```

## Validation

Command (exit 0)

```sh
python3 -m py_compile scripts/ai/lib/rsi_auto_emit.py scripts/ai/aq-land scripts/ai/aq-help-center scripts/testing/test-rsi-auto-emit.py
```

No output.

Command (exit 0)

```sh
python3 scripts/testing/test-rsi-auto-emit.py
```

```text
..127.0.0.1 - - [14/Dec/2026 20:49:33] "GET / HTTP/1.1" 200 -
.
----------------------------------------------------------------------
Ran 3 tests in 0.700s

OK
```

Command (exit 0)

```sh
ruff check scripts/ai/lib/rsi_auto_emit.py scripts/testing/test-rsi-auto-emit.py
```

```text
All checks passed!
```

Command (exit 0)

```sh
bash scripts/governance/check-script-header-standards.sh
```

```text
[script-header] PASS: header standards validated (1 files checked).
```

Command (exit 0)

```sh
bash scripts/governance/tier0.d/check-ci-test-coverage.sh
```

```text
[tier0.d/check-ci-test-coverage] PASS (861 tests: 774 declared, 87 exempt)
```

The emitter tests used a temporary reporter and state directory. The Help Center test ran the CLI against a real loopback HTTP listener. The aq-land fixture sets STUB_DIR, which suppresses emission in record_failure. The full aq-land suite was outside this validation run.
