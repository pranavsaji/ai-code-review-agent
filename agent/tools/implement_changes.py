import os, re, shutil, subprocess, json, time
from typing import Dict, Any, Optional, List
from pathlib import Path
from github import Github
from .git_utils import git_branch_and_commit, git_push

def _run_or_skip(exe: str, args: List[str], cwd: str) -> str:
    if not shutil.which(exe):
        return f"{exe} not installed; skipped."
    try:
        out = subprocess.check_output([exe] + args, cwd=cwd, stderr=subprocess.STDOUT, text=True)
        return out
    except subprocess.CalledProcessError as e:
        return e.output

def apply_safe_fixes(repo_path: str) -> Dict[str, str]:
    results = {}
    results["isort"] = _run_or_skip("isort", ["."], repo_path)
    results["black"] = _run_or_skip("black", ["."], repo_path)
    # Basic cleanup: remove obvious dead __pycache__ etc.
    for p in Path(repo_path).rglob("__pycache__"):
        try:
            shutil.rmtree(p)
        except Exception:
            pass
    return results

def open_github_pr(repo_path: str, remote_url: str, branch: str, base: str, title: str, body: str, github_token: str) -> Optional[str]:
    # Only supports https://github.com/{owner}/{repo}.git
    m = re.match(r".*github\.com[:/](?P<owner>[^/]+)/(?P<repo>[^/.]+)(\.git)?", remote_url or "")
    if not m:
        return None
    owner, repo = m.group("owner"), m.group("repo")
    gh = Github(github_token)
    r = gh.get_repo(f"{owner}/{repo}")
    pr = r.create_pull(title=title, body=body, head=branch, base=base)
    return pr.html_url

def implement_changes(repo_path: str, remote_url: str, github_token: Optional[str], base_branch: str = "main") -> Dict[str, Any]:
    branch_name = "code-review/ai-fixes"
    # apply tooling-based safe fixes
    tools_out = apply_safe_fixes(repo_path)
    # commit and branch
    git_branch_and_commit(repo_path, branch_name, "chore: apply safe auto-fixes (black/isort)")
    pr_url = None
    # try push & PR if possible
    pushed_remote = git_push(repo_path, "origin", branch_name)
    if github_token and pushed_remote:
        pr_url = open_github_pr(
            repo_path=repo_path,
            remote_url=pushed_remote,
            branch=branch_name,
            base=base_branch,
            title="AI Code Review – Safe Auto-fixes",
            body="This PR applies safe formatting/import fixes (black/isort).",
            github_token=github_token,
        )
    return {"tools_output": tools_out, "branch": branch_name, "pr_url": pr_url}
