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

```sh
python3 scripts/testing/test-rsi-auto-emit.py
```

```text
..127.0.0.1 - - [15/Dec/2026 08:20:05] "GET / HTTP/1.1" 200 -
Cannot start AQ-OS Help Center at http://127.0.0.1:42471/: [Errno 98] Address already in use
...
----------------------------------------------------------------------
Ran 5 tests in 1.744s

OK
AQ-OS Help Center is already running at http://127.0.0.1:34425/
```

The suite exercised deduplication, retry after reporter failure, and a real `aq-rsi report` with malformed state and an error beginning with a dash. Its backlog, workaround file, and A2A event log used temporary paths. The output of `git status --short` was identical before and after the run.

The Help Center test called `run_server` with two real loopback listeners. It verified reuse of a Help Center listener and emission on a collision with an unrelated listener. The aq-land test called `Land.record_failure` with a mocked emitter and verified that test mode suppressed a second call.

Both commands exited 0 without output.

```sh
python3 -m py_compile scripts/ai/lib/rsi_auto_emit.py scripts/ai/aq-help-center scripts/ai/aq-land scripts/testing/test-rsi-auto-emit.py
python3 -m json.tool config/ci-checks.json > /dev/null
```
