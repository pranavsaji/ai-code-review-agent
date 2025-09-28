import subprocess, json, shutil
from typing import Dict, Any, List
from pathlib import Path

def _run(cmd: List[str], cwd: str) -> str:
    try:
        out = subprocess.check_output(cmd, cwd=cwd, stderr=subprocess.STDOUT, text=True)
        return out
    except subprocess.CalledProcessError as e:
        return e.output

def run_flake8(repo_path: str) -> str:
    if not shutil.which("flake8"):
        return "flake8 not installed; skipped."
    return _run(["flake8", "."], cwd=repo_path)

def run_bandit(repo_path: str) -> str:
    if not shutil.which("bandit"):
        return "bandit not installed; skipped."
    return _run(["bandit", "-r", "."], cwd=repo_path)

def run_radon(repo_path: str) -> str:
    if not shutil.which("radon"):
        return "radon not installed; skipped."
    cc = _run(["radon", "cc", "-s", "-a", "."], cwd=repo_path)
    mi = _run(["radon", "mi", "-s", "."], cwd=repo_path)
    return f"Complexity:\n{cc}\n\nMaintainability:\n{mi}"

def collect_static_report(repo_path: str) -> Dict[str, str]:
    return {
        "flake8": run_flake8(repo_path),
        "bandit": run_bandit(repo_path),
        "radon": run_radon(repo_path),
    }
