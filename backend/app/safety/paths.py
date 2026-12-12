"""Path guard: every sandbox file access goes through safe_path().

How it works:
  1. reject empty paths, NUL bytes and absolute paths;
  2. resolve() the path - this follows every '..' and every symlink to the REAL location;
  3. the real location must still be inside the sandbox root;
  4. no hidden part ('.git', '.env', ...) is allowed;
  5. only plain text files with an allowed extension can be read, with a size limit.
"""
import os
from pathlib import Path

from app import config
from app.safety import SandboxError

ALLOWED_SUFFIXES = {".py", ".json", ".log", ".md", ".txt", ".sql", ".toml", ".ini", ".cfg"}
MAX_FILE_BYTES = 200_000


class PathNotAllowed(SandboxError):
    pass


def safe_path(relative: str, root: Path | None = None) -> Path:
    """Return the real, resolved path of `relative` inside the sandbox, or raise PathNotAllowed."""
    root = (root or config.sandbox_repo_dir()).resolve()
    if not relative or not relative.strip():
        raise PathNotAllowed("empty path")
    if "\x00" in relative:
        raise PathNotAllowed("invalid character in path")
    candidate = Path(relative)
    if candidate.is_absolute():
        raise PathNotAllowed("absolute paths are not allowed; use a path relative to the sandbox root")

    real = (root / candidate).resolve()          # follows '..' and symlinks
    if real != root and not real.is_relative_to(root):
        raise PathNotAllowed(f"'{relative}' points outside the sandbox")
    if any(part.startswith(".") for part in real.relative_to(root).parts):
        raise PathNotAllowed(f"'{relative}' is a hidden or version-control path")
    return real


def read_text_file(relative: str) -> dict:
    """Read an allowed text file from the sandbox."""
    path = safe_path(relative)
    if not path.exists():
        raise PathNotAllowed(f"'{relative}' does not exist")
    if not path.is_file():
        raise PathNotAllowed(f"'{relative}' is not a file")
    if path.suffix not in ALLOWED_SUFFIXES:
        raise PathNotAllowed(f"files of type '{path.suffix or 'none'}' cannot be read")
    size = path.stat().st_size
    with open(path, "rb") as fh:
        data = fh.read(MAX_FILE_BYTES)
    return {
        "path": str(path.relative_to(config.sandbox_repo_dir())),
        "size_bytes": size,
        "truncated": size > MAX_FILE_BYTES,
        "content": data.decode("utf-8", errors="replace"),
    }


def iter_text_files(subdir: str = ".") -> list[str]:
    """All readable text files under a sandbox folder, as relative paths.

    Does not follow symlinked folders, skips hidden folders, and re-checks every
    file with safe_path() (so a symlinked FILE pointing outside is skipped).
    """
    root = config.sandbox_repo_dir()
    start = safe_path(subdir) if subdir != "." else root
    found = []
    for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__pycache__")
        for name in sorted(filenames):
            rel = str((Path(dirpath) / name).relative_to(root))
            try:
                real = safe_path(rel)
            except PathNotAllowed:
                continue
            if real.suffix in ALLOWED_SUFFIXES and real.is_file():
                found.append(rel)
    return found
