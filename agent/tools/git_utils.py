# agent/tools/git_utils.py
import subprocess
from typing import Optional

def git_branch_and_commit(repo_path: str, branch_name: str, message: str) -> None:
    subprocess.check_call(["git", "-C", repo_path, "checkout", "-B", branch_name])
    subprocess.check_call(["git", "-C", repo_path, "add", "-A"])
    # Commit may no-op if nothing changed
    try:
        subprocess.check_call(["git", "-C", repo_path, "commit", "-m", message])
    except subprocess.CalledProcessError:
        pass

def git_push(repo_path: str, remote_name: str = "origin", branch_name: str = "code-review/ai-fixes") -> Optional[str]:
    try:
        subprocess.check_call(
            ["git", "-C", repo_path, "push", "-u", remote_name, branch_name],
            stderr=subprocess.STDOUT
        )
        url = subprocess.check_output(
            ["git", "-C", repo_path, "remote", "get-url", remote_name]
        ).decode().strip()
        return url
    except subprocess.CalledProcessError:
        return None
