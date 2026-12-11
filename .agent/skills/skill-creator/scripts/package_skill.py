#!/usr/bin/env python3
"""
Skill Packager - Creates a distributable .skill file of a skill folder

Usage:
    aqd skill package <path/to/skill-folder> [output-directory]

Example:
    aqd skill package .agent/skills/my-skill
    aqd skill package .agent/skills/my-skill ./dist
"""

import argparse
import fnmatch
import errno
import os
import shutil
import stat
import sys
import tempfile
import time
import zipfile
from pathlib import Path

try:
    from scripts.quick_validate import validate_skill
except ImportError:  # run by path (aqd skill package): sibling modules are importable directly
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from quick_validate import validate_skill

# Patterns to exclude when packaging skills.
EXCLUDE_DIRS = {"__pycache__", "node_modules"}
EXCLUDE_GLOBS = {"*.pyc"}
EXCLUDE_FILES = {".DS_Store"}
# Directories excluded only at the skill root (not when nested deeper).
ROOT_EXCLUDE_DIRS = {"evals"}


def should_exclude(rel_path: Path) -> bool:
    """Check if a path should be excluded from packaging."""
    parts = rel_path.parts
    if any(part in EXCLUDE_DIRS for part in parts):
        return True
    # rel_path is relative to skill_path.parent, so parts[0] is the skill
    # folder name and parts[1] (if present) is the first subdir.
    if len(parts) > 1 and parts[1] in ROOT_EXCLUDE_DIRS:
        return True
    name = rel_path.name
    if name in EXCLUDE_FILES:
        return True
    return any(fnmatch.fnmatch(name, pat) for pat in EXCLUDE_GLOBS)


def _zip_date_time(mtime: float) -> tuple:
    """ZipInfo only represents 1980-2107; Nix store files carry epoch-1 mtimes."""
    stamp = time.localtime(mtime)[:6]
    if stamp[0] < 1980:
        return (1980, 1, 1, 0, 0, 0)
    if stamp[0] > 2107:
        return (2107, 12, 31, 23, 59, 58)
    return stamp


def package_skill(skill_path, output_dir=None):
    """
    Package a skill folder into a .skill file.

    Args:
        skill_path: Path to the skill folder
        output_dir: Optional output directory for the .skill file (defaults to current directory)

    Returns:
        Path to the created .skill file, or None if error
    """
    skill_path = Path(skill_path).resolve()

    # Validate skill folder exists
    if not skill_path.exists():
        print(f"❌ Error: Skill folder not found: {skill_path}")
        return None

    if not skill_path.is_dir():
        print(f"❌ Error: Path is not a directory: {skill_path}")
        return None

    # Validate SKILL.md exists
    skill_md = skill_path / "SKILL.md"
    try:
        md_mode = skill_md.lstat().st_mode
    except OSError:
        print(f"❌ Error: SKILL.md not found in {skill_path}")
        return None
    if not stat.S_ISREG(md_mode):
        print(f"❌ Error: SKILL.md must be a regular file, not a link or special file: {skill_md}")
        return None

    # Run validation before packaging
    print("🔍 Validating skill...")
    valid, message = validate_skill(skill_path)
    if not valid:
        print(f"❌ Validation failed: {message}")
        print("   Please fix the validation errors before packaging.")
        return None
    print(f"✅ {message}\n")

    # Determine output location
    skill_name = skill_path.name
    if output_dir:
        output_path = Path(output_dir).resolve()
        output_path.mkdir(parents=True, exist_ok=True)
    else:
        output_path = Path.cwd()

    skill_filename = output_path / f"{skill_name}.skill"

    # Never write through a destination link or over a directory.
    if skill_filename.is_symlink() or skill_filename.is_dir():
        print(f"❌ Error: destination must not be a symlink or directory: {skill_filename}")
        return None

    # Build in a private, exclusively created staging file (mode 0600) next to the destination,
    # keep it and the destination out of the manifest, and publish atomically after the ZIP closes.
    fd, staging_name = tempfile.mkstemp(dir=output_path, prefix=".skill-staging-", suffix=".tmp")
    os.close(fd)
    staging = Path(staging_name).resolve()
    final = (output_path / f"{skill_name}.skill").resolve()
    try:
        with zipfile.ZipFile(staging, 'w', zipfile.ZIP_DEFLATED) as zipf:
            def _fail(exc: OSError) -> None:
                raise OSError(f"cannot read {exc.filename}: {exc.strerror or exc}") from exc

            # fwalk descends by directory fd without following links, so a parent swapped for a
            # symlink after enumeration cannot pull in files from outside the skill tree.
            for dirpath, dirnames, filenames, dirfd in os.fwalk(skill_path, follow_symlinks=False, onerror=_fail):
                base = Path(dirpath)
                kept = []
                for d in sorted(dirnames):
                    if stat.S_ISLNK(os.stat(d, dir_fd=dirfd, follow_symlinks=False).st_mode):
                        print(f"  Skipped symlink: {(base / d).relative_to(skill_path.parent)}")
                    else:
                        kept.append(d)
                dirnames[:] = kept
                for fname in sorted(filenames):
                    file_path = base / fname
                    arcname = file_path.relative_to(skill_path.parent)
                    if file_path.resolve() in (staging, final) or should_exclude(arcname):
                        print(f"  Skipped: {arcname}")
                        continue
                    try:
                        fdesc = os.open(fname, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dirfd)
                    except OSError as exc:
                        if exc.errno == errno.ELOOP:
                            print(f"  Skipped symlink: {arcname}")
                            continue
                        raise OSError(f"cannot read {file_path}: {exc.strerror or exc}") from exc
                    with os.fdopen(fdesc, "rb") as fh:
                        st = os.fstat(fh.fileno())
                        if not stat.S_ISREG(st.st_mode):
                            print(f"  Skipped (not a regular file): {arcname}")
                            continue
                        info = zipfile.ZipInfo(arcname.as_posix(), date_time=_zip_date_time(st.st_mtime))
                        info.external_attr = (stat.S_IMODE(st.st_mode) & 0o755 | 0o644) << 16
                        info.compress_type = zipfile.ZIP_DEFLATED
                        info.file_size = st.st_size  # lets zipfile pick ZIP64 when streaming
                        with zipf.open(info, "w") as dest:
                            shutil.copyfileobj(fh, dest, 1024 * 1024)
                    print(f"  Added: {arcname}")
        # mkstemp creates 0600; publish with the caller's umask, not a forced mode.
        current_umask = os.umask(0)
        os.umask(current_umask)
        os.chmod(staging, 0o666 & ~current_umask)
        if skill_filename.is_symlink() or skill_filename.is_dir():
            raise OSError(f"destination changed during packaging: {skill_filename}")
        os.replace(staging, skill_filename)

        print(f"\n✅ Successfully packaged skill to: {skill_filename}")
        return skill_filename

    except Exception as e:
        print(f"❌ Error creating .skill file: {e}")
        return None
    finally:
        if staging.exists():
            staging.unlink()


def main():
    parser = argparse.ArgumentParser(description="Package a skill folder into a distributable .skill file.")
    parser.add_argument("skill_path", help="path to the skill folder")
    parser.add_argument("output_dir", nargs="?", default=None, help="output directory (default: current directory)")
    args = parser.parse_args()

    print(f"📦 Packaging skill: {args.skill_path}")
    if args.output_dir:
        print(f"   Output directory: {args.output_dir}")
    print()

    sys.exit(0 if package_skill(args.skill_path, args.output_dir) else 1)


if __name__ == "__main__":
    main()
