import os, shutil, tempfile, zipfile, re, subprocess
from pathlib import Path
from typing import Tuple, Optional
from git import Repo

def is_github_url(s: str) -> bool:
    return bool(re.match(r"^https?://(www\.)?github\.com/[^/]+/[^/]+", s.strip()))

def clone_or_update_repo(src: str, workdir: Optional[str]=None) -> Tuple[str, str]:
    """
    Returns (repo_path, remote_url)
    - If src is a GitHub URL, clone into a temp dir (or reuse if cached).
    - If src is a local path, copy to temp dir (to avoid in-place edits).
    """
    if workdir is None:
        workdir = tempfile.mkdtemp(prefix="repo_")

    if is_github_url(src):
        repo_path = os.path.join(workdir, "repo")
        Repo.clone_from(src, repo_path, depth=1)
        return repo_path, src
    else:
        # local path
        src = os.path.abspath(src)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Path not found: {src}")
        repo_path = os.path.join(workdir, "repo")
        shutil.copytree(src, repo_path, dirs_exist_ok=True)
        # detect remote
        remote_url = ""
        git_dir = os.path.join(repo_path, ".git")
        if os.path.exists(git_dir):
            try:
                url = subprocess.check_output(
                    ["git", "-C", repo_path, "remote", "get-url", "origin"],
                    stderr=subprocess.DEVNULL,
                ).decode().strip()
                remote_url = url
            except Exception:
                remote_url = ""
        return repo_path, remote_url

def extract_zip_to_temp(zip_path: str) -> str:
    tmpdir = tempfile.mkdtemp(prefix="zip_")
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(tmpdir)
    # heuristically pick the single top-level folder, else use tmpdir
    entries = list(Path(tmpdir).iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return str(entries[0])
    return tmpdir
