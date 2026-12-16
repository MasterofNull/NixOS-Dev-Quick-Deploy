#!/usr/bin/env bash
# Credential origin binding: a stored credential may only be sent to the origin it was configured for.
# Sourced by sync-docs-to-ai.sh and aq-trading; compare origins with _origin, never raw URL strings.

# _origin <url>: print the normalized scheme://host:port (lowercased, default ports filled in), or
# "invalid:<url>" when the URL does not parse, so two invalid URLs never compare equal to a valid one.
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
