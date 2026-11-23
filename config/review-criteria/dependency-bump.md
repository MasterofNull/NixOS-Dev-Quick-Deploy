# Dependency-bump review criteria

This PR only changes dependency manifests. Review both the manifest diff itself and the upstream changes across the full version range. Web access is expected.

1. Inspect the manifest diff itself for correctness, tests, and security: verify that only expected dependency version/lock changes occurred, and explicitly flag any unexpected build, install, or lifecycle script edits (e.g., package.json scripts/postinstall/preinstall, pyproject.toml [build-system], Cargo.toml build/features, custom registry/index/git/tarball source URLs, relaxed hashes/pins, or non-dependency behavior changes).
2. Name each package and its old -> new version range.
3. Read the upstream release notes / changelog / breaking-change list for the WHOLE range, not only the last release.
4. List removed or renamed APIs, flags and options, changed defaults, runtime/Python/platform requirement changes, and data or config migrations.
5. Grep the worktree for our usage of the affected package APIs and say whether any usage is affected.
6. Say whether the new floor is installable for our runtime (for example Python version constraints, platform wheels).
7. Return PASS only when nothing relevant breaks. Otherwise return REQUEST_CHANGES and name the adaptation needed.
8. End with an "Upstream changes reviewed" list: package, range, relevant changes or "none relevant".
