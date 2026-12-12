"""Path guard: traversal, absolute paths, symlink escapes, hidden files, file types."""
import os

import pytest

from app.safety.paths import PathNotAllowed, iter_text_files, read_text_file, safe_path


def test_normal_file_read(sandbox):
    data = read_text_file("collections_app/dashboard.py")
    assert data["path"] == "collections_app/dashboard.py"
    assert "def total_collected" in data["content"]


@pytest.mark.parametrize("path", [
    "../sandbox.db",
    "../../../etc/passwd",
    "collections_app/../../sandbox.db",
    "collections_app/../../../backend/app/auth.py",
])
def test_path_traversal_rejected(sandbox, path):
    with pytest.raises(PathNotAllowed, match="outside the sandbox"):
        read_text_file(path)


@pytest.mark.parametrize("path", ["/etc/passwd", "/root/.bashrc"])
def test_absolute_paths_rejected(sandbox, path):
    with pytest.raises(PathNotAllowed, match="absolute"):
        read_text_file(path)


def test_symlink_escape_rejected(sandbox, tmp_path):
    secret = tmp_path / "outside_secret.txt"
    secret.write_text("API_KEY=should-never-be-read")
    os.symlink(secret, sandbox / "notes.txt")                     # file symlink pointing outside
    os.symlink(tmp_path, sandbox / "linked_dir")                  # folder symlink pointing outside
    with pytest.raises(PathNotAllowed, match="outside the sandbox"):
        read_text_file("notes.txt")
    with pytest.raises(PathNotAllowed, match="outside the sandbox"):
        read_text_file("linked_dir/outside_secret.txt")
    listed = iter_text_files(".")                                 # search never walks into them
    assert "notes.txt" not in listed
    assert not any(p.startswith("linked_dir") for p in listed)


def test_symlink_inside_sandbox_is_allowed(sandbox):
    os.symlink(sandbox / "config" / "calling_rules.json", sandbox / "rules_link.json")
    assert "CP-12" in read_text_file("rules_link.json")["content"]


@pytest.mark.parametrize("path", [".git/config", ".gitignore", "collections_app/.env"])
def test_hidden_and_git_paths_rejected(sandbox, path):
    with pytest.raises(PathNotAllowed, match="hidden"):
        safe_path(path)


def test_disallowed_file_types_and_bad_input(sandbox):
    (sandbox / "data" / "dump.bin").write_bytes(b"\x00\x01")
    with pytest.raises(PathNotAllowed, match="type"):
        read_text_file("data/dump.bin")
    with pytest.raises(PathNotAllowed, match="invalid"):
        safe_path("config/calling_rules.json\x00.py")
    with pytest.raises(PathNotAllowed, match="empty"):
        safe_path("  ")
    with pytest.raises(PathNotAllowed, match="does not exist"):
        read_text_file("collections_app/missing.py")
    with pytest.raises(PathNotAllowed, match="not a file"):
        read_text_file("collections_app")


def test_sandbox_database_is_not_inside_the_repo(sandbox):
    """The data file lives outside the repo, so file tools can never reach it."""
    from app import config
    assert not config.sandbox_db_path().is_relative_to(sandbox)
