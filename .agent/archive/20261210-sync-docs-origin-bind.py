p = "scripts/data/sync-docs-to-ai.sh"
s = open(p).read()


def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


rep('''AIDB_BASE_URL="${_caller_aidb_base_url:-${AIDB_URL}}"
''', '''AIDB_BASE_URL="${_caller_aidb_base_url:-${AIDB_URL}}"
API_KEY_FILE_OVERRIDE=""
''')

rep('''AIDB_API_KEY_FILE="${AIDB_API_KEY_FILE:-/run/secrets/aidb_api_key}"
AIDB_API_KEY="${AIDB_API_KEY:-}"
if [[ -z "$AIDB_API_KEY" && -f "$AIDB_API_KEY_FILE" ]]; then
    AIDB_API_KEY=$(<"$AIDB_API_KEY_FILE")
fi
''', '''AIDB_API_KEY_FILE="${AIDB_API_KEY_FILE:-/run/secrets/aidb_api_key}"
# The stored AIDB credential is bound to the configured AIDB origin (AIDB_URL). It is resolved after
# option parsing, once the target origin is known, and is never sent to any other origin.
_origin() {
    local url="${1,,}" scheme host port
    if [[ ! "$url" =~ ^(https?)://([^/:@?#]+)(:([0-9]+))?([/?#].*)?$ ]]; then
        printf 'invalid:%s' "$url"
        return 0
    fi
    scheme="${BASH_REMATCH[1]}"; host="${BASH_REMATCH[2]}"; port="${BASH_REMATCH[4]}"
    if [[ -z "$port" ]]; then
        [[ "$scheme" == https ]] && port=443 || port=80
    fi
    printf '%s://%s:%s' "$scheme" "$host" "$port"
}
''')

rep('''  --project NAME    Project name recorded in AIDB (default: ${PROJECT_NAME})
''', '''  --project NAME    Project name recorded in AIDB (default: ${PROJECT_NAME})
  --api-key-file F  Explicit credential file; required to authenticate to an AIDB origin other than
                    the configured one (the stored key is never sent elsewhere)
''')

rep('''        --project)
            PROJECT_NAME="$2"
            shift 2
            ;;
''', '''        --project)
            PROJECT_NAME="$2"
            shift 2
            ;;
        --api-key-file)
            API_KEY_FILE_OVERRIDE="$2"
            shift 2
            ;;
''')

rep('''log_info "Verifying AI-Optimizer availability at ${AIDB_BASE_URL}"''', '''_stored_key="${AIDB_API_KEY:-}"
AIDB_API_KEY=""
if [[ -n "$API_KEY_FILE_OVERRIDE" || -n "${AIDB_API_KEY_OVERRIDE:-}" ]]; then
    # Explicit caller-supplied credential: sent to the named origin.
    if [[ -n "$API_KEY_FILE_OVERRIDE" ]]; then
        [[ -r "$API_KEY_FILE_OVERRIDE" ]] || { log_error "--api-key-file not readable"; exit 1; }
        AIDB_API_KEY=$(<"$API_KEY_FILE_OVERRIDE")
    else
        AIDB_API_KEY="$AIDB_API_KEY_OVERRIDE"
    fi
elif [[ "$(_origin "$AIDB_BASE_URL")" == "$(_origin "$AIDB_URL")" ]]; then
    AIDB_API_KEY="$_stored_key"
    if [[ -z "$AIDB_API_KEY" && -f "$AIDB_API_KEY_FILE" ]]; then
        AIDB_API_KEY=$(<"$AIDB_API_KEY_FILE")
    fi
else
    log_warning "Target origin differs from the configured AIDB origin; the stored AIDB key is NOT sent (pass --api-key-file or AIDB_API_KEY_OVERRIDE to authenticate explicitly)"
fi

log_info "Verifying AI-Optimizer availability at ${AIDB_BASE_URL}"''')
open(p, "w").write(s)
print("ok")
