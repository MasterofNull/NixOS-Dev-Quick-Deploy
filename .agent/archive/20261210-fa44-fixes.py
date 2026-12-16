def edit(path, pairs):
    s = open(path).read()
    for a, b in pairs:
        assert s.count(a) == 1, (path, a[:70])
        s = s.replace(a, b)
    open(path, "w").write(s)


edit(".agent/skills/skill-creator/eval-viewer/generate_review.py", [
    ("import base64\nimport json\n", "import base64\nimport contextlib\nimport fcntl\nimport json\n"),
    ('''def write_feedback_atomic(feedback_path: Path, data: dict) -> None:''', '''@contextlib.contextmanager
def feedback_lock(workspace: Path):
    """Exclusive workspace-scoped lock held across the revision read, check and atomic replace, so two
    viewer processes on one workspace cannot both pass the revision check (lost update)."""
    fd = os.open(workspace / ".feedback.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # closing releases the flock


def write_feedback_atomic(feedback_path: Path, data: dict) -> None:'''),
    ('''        current, _warning = load_feedback_file(self.feedback_path, self.workspace)
        current_rev = current["revision"] if current else 0
        if base is not None and base != current_rev:
            self._send_json(409, {"error": "stale revision", "revision": current_rev})
            return
        clean["revision"] = current_rev + 1
        try:
            write_feedback_atomic(self.feedback_path, clean)
        except OSError as e:
            self._send_json(500, {"error": f"could not save feedback: {e.strerror or 'I/O error'}"})
            return
        self._send_json(200, {"ok": True, "revision": clean["revision"]})''', '''        try:
            with feedback_lock(self.workspace):
                current, _warning = load_feedback_file(self.feedback_path, self.workspace)
                current_rev = current["revision"] if current else 0
                if base is not None and base != current_rev:
                    self._send_json(409, {"error": "stale revision", "revision": current_rev})
                    return
                clean["revision"] = current_rev + 1
                write_feedback_atomic(self.feedback_path, clean)
        except OSError as e:
            self._send_json(500, {"error": f"could not save feedback: {e.strerror or 'I/O error'}"})
            return
        self._send_json(200, {"ok": True, "revision": clean["revision"]})'''),
])

edit(".agent/skills/aidb-knowledge/scripts/docs_lookup.py", [
    ('''        if args.show.is_absolute():
            target = args.show
        elif (REPO_ROOT / args.show).is_file():
            target = REPO_ROOT / args.show
        else:
            target = docs_dir / args.show
''', '''        # Relative names resolve against the selected docs dir first, then the repo root.
        if args.show.is_absolute():
            target = args.show
        elif (docs_dir / args.show).is_file():
            target = docs_dir / args.show
        else:
            target = REPO_ROOT / args.show
'''),
])

edit("scripts/data/sync-docs-to-ai.sh", [
    ("synced=0\nskipped=0\n", "synced=0\nskipped=0\nfailed=0\n"),
    ('''        log_warning "No response for ${relative_path}; skipping"
        ((skipped++)) || true
        continue''', '''        log_warning "Upload failed for ${relative_path} (no response from AIDB)"
        ((failed++)) || true
        continue'''),
    ('''log_info "Documentation sync complete: ${synced} files processed, ${skipped} skipped."''',
     '''log_info "Documentation sync complete: ${synced} files processed, ${skipped} skipped, ${failed} failed."
if [[ "$failed" -gt 0 ]]; then
    log_error "${failed} document upload(s) failed"
    exit 1
fi'''),
])
print("ok")
