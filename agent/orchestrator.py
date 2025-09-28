# agent/orchestrator.py
import json
from typing import Dict, Any, Optional, Tuple, List

from langchain_openai import ChatOpenAI
from langchain_core.tools import Tool
from langchain.agents import AgentExecutor, create_react_agent  # kept if you use elsewhere

from .tools.repo_loader import clone_or_update_repo, extract_zip_to_temp
from .tools.code_indexer import load_documents, build_vector_index
from .tools.static_checks import collect_static_report
from .tools.implement_changes import implement_changes
from config import OPENAI_MODEL

# Your baseline system prompt
SYSTEM_PROMPT = open(__file__.replace("orchestrator.py", "prompts/system_review.md")).read()

# Strong bias away from style feedback when functional_only=True
FUNCTIONAL_REVIEW_PROMPT = """You are a senior software engineer performing a code review.

Focus ONLY on substantive, functional and architectural issues. DO NOT mention:
  - line length, blank lines, import order, naming/PEP8, formatting, lint/flake8 topics.
  - minor nitpicks or subjective style preferences.

Look for:
  1) Correctness/reliability risks (edge cases, error handling, race conditions).
  2) Security & privacy issues (secrets, injection, unsafe subprocess, path traversal).
  3) API/SDK misuse and brittle assumptions (IO, network, retries, timeouts).
  4) Resource handling, performance footguns, N+1 scans, large memory spikes.
  5) Dead code / unwanted assets (large binaries, logs, dumps), duplication, unclear boundaries.
  6) Testability & observability: missing tests around critical logic, logging that hides failures.
  7) Safer/easier alternative approaches when they reduce risk/complexity.

Output **JSON** with:
{
  "summary": "2-4 sentence overview (no style).",
  "issues": [
    {
      "priority": "high|medium|low",
      "title": "short, specific finding",
      "detail": "what’s wrong + why it matters",
      "files": ["path:line?","..."],
      "suggestion": "specific, actionable fix",
      "exact_fixes": [
        {"file":"path","line":123,"patch":"short diff snippet"}
      ]
    }
  ],
  "next_steps": ["small prioritized actions list (no style)"]
}
"""

# --------------------- minimal style line filter for static -------------------

_STYLE_CODES = {
    "E1", "E2", "E3", "E5", "W2", "W3",
    "E501", "E302", "E303", "E305", "E402", "W291", "W293",
}

def _line_is_style_only(line: str) -> bool:
    parts = (line or "").split()
    for p in parts:
        p = p.strip(":,()")
        if not p:
            continue
        if p[0] in {"E", "W"} and p[1:].isdigit():
            if p in _STYLE_CODES:
                return True
            fam = p[0] + p[1]
            if fam in {"E1", "E2", "E3", "E5", "W2", "W3"}:
                return True
    return False

def _filter_static_for_llm(static_report: Dict[str, Any], functional_only: bool) -> Dict[str, Any]:
    if not functional_only or not static_report:
        return static_report or {}
    out = {}
    for tool, body in (static_report or {}).items():
        if str(tool).lower() == "flake8":
            continue
        if isinstance(body, str):
            lines = body.splitlines()
            keep = [ln for ln in lines if not _line_is_style_only(ln)]
            out[tool] = "\n".join(keep).strip()
        else:
            out[tool] = body
    return out

# ------------------------ summarize repo for LLM context ----------------------

def _summary_for_llm(repo_path: str, top_k: int = 40) -> Tuple[str, Any]:
    docs, _ = load_documents(repo_path)
    if not docs:
        return "No code files found.", None
    index = build_vector_index(docs)
    results = index.similarity_search(
        "core modules, entrypoints, API handlers, tests, config, setup, security-sensitive code",
        k=min(top_k, len(docs)),
    )
    lines = []
    for d in results:
        lines.append(
            f"FILE: {d.metadata.get('path')} (chunk {d.metadata.get('chunk')})\n"
            f"{d.page_content[:700]}"
        )
    return "\n\n".join(lines), index

# ----------------------- NEW: infer project intent/tool -----------------------

_INTENT_PROMPT = """You are summarizing a software repository to infer its purpose.

From the provided snippets (README, setup/config, entry files, and representative code),
produce concise JSON describing intent and expected behavior.

Return **ONLY** JSON:

{
  "summary": "1-3 sentences describing what the project is/does (no marketing).",
  "key_features": ["bullet of core features or workflows"],
  "entrypoints": ["files or commands a user runs (e.g., streamlit app.py, cli 'python -m foo')"],
  "inputs_outputs": ["important inputs (env vars, files, endpoints) and outputs (artifacts, APIs, UI)"]
}
"""

def infer_project_intent(repo_path: str) -> Dict[str, Any]:
    """
    Use README + key config + 'obvious' entry files + representative code chunks to infer purpose.
    Returns a small JSON dict.
    """
    docs, _ = load_documents(repo_path)
    if not docs:
        return {"summary": "No files found.", "key_features": [], "entrypoints": [], "inputs_outputs": []}

    # Prefer these first
    priority_names = (
        "README.md", "README.rst", "pyproject.toml", "setup.py", "setup.cfg",
        "requirements.txt", "package.json", "Pipfile", "Pipfile.lock",
        "Makefile", "Dockerfile", "docker-compose.yml",
        "apps/streamlit_app.py", "app.py", "main.py",
    )

    head: List[str] = []
    # collect priority files
    for d in docs:
        p = (d.metadata or {}).get("path") or ""
        name = p.split("/")[-1]
        if p in priority_names or name in priority_names:
            head.append(f"FILE: {p}\n{d.page_content[:1200]}")

    # fall back: take a few representative code chunks
    index = build_vector_index(docs)
    extras = index.similarity_search("project purpose overview main entry cli server web ui pipeline", k=12)
    for d in extras:
        p = (d.metadata or {}).get("path") or ""
        head.append(f"FILE: {p}\n{d.page_content[:600]}")

    llm = ChatOpenAI(model=OPENAI_MODEL, temperature=0)
    prompt = f"{_INTENT_PROMPT}\n\nSNIPPETS:\n" + "\n\n".join(head)[:16000]
    resp = llm.invoke(prompt)
    txt = (resp.content or "").strip()

    # Unfence if necessary
    if txt.startswith("```"):
        txt = txt.strip("`")
        if txt.lower().startswith("json"):
            txt = txt[4:].strip()

    try:
        return json.loads(txt)
    except Exception:
        # very defensive fallback
        return {
            "summary": txt[:500] or "Could not parse project intent.",
            "key_features": [],
            "entrypoints": [],
            "inputs_outputs": []
        }

def build_tools():
    """
    Expose both static checks and project intent as Tools (useful if you later run a ReAct agent).
    """
    return [
        Tool(
            name="collect_static_report",
            description="Run static analysis tools (flake8, bandit, radon). Returns a dict of outputs.",
            func=lambda repo_path: json.dumps(collect_static_report(repo_path)),
        ),
        Tool(
            name="infer_project_intent",
            description="Analyze the repository to summarize its purpose, key features, entrypoints and IO.",
            func=lambda repo_path: json.dumps(infer_project_intent(repo_path)),
        ),
    ]

# ---------------------------------- main API ---------------------------------

def analyze_repo(src: str, zip_file: Optional[str] = None, functional_only: bool = True) -> Dict[str, Any]:
    """
    Analyze a repository or zip.
    functional_only=True => prompt forbids style/pep8 feedback and filters style noise.
    """
    # Locate code
    if zip_file:
        repo_path = extract_zip_to_temp(zip_file)
        remote = ""
    else:
        repo_path, remote = clone_or_update_repo(src)

    # Build context
    corpus, _index = _summary_for_llm(repo_path)
    raw_static_report = collect_static_report(repo_path)
    llm_static_report = _filter_static_for_llm(raw_static_report, functional_only)

    # NEW: infer project intent (passed to the reviewer prompt)
    project_intent = infer_project_intent(repo_path)

    llm = ChatOpenAI(model=OPENAI_MODEL, temperature=0)
    system_text = FUNCTIONAL_REVIEW_PROMPT if functional_only else SYSTEM_PROMPT

    prompt = f"""SYSTEM:
{system_text}

CONTEXT:
REPO_PATH: {repo_path}
REMOTE: {remote or "N/A"}

PROJECT_INTENT (JSON):
{json.dumps(project_intent, indent=2)[:4000]}

STATIC_ANALYSIS (JSON-ish, style filtered={functional_only}):
{json.dumps(llm_static_report, indent=2)[:6000]}

SELECTED_CODE:
{corpus[:12000]}

Task: Use PROJECT_INTENT to judge whether the code is achieving the intended behaviors.
Produce the JSON per schema (no style remarks).
"""

    resp = llm.invoke(prompt)

    content = (resp.content or "").strip()
    if content.startswith("```"):
        content = content.strip("`")
        if content.lower().startswith("json"):
            content = content[4:].strip()

    try:
        parsed = json.loads(content)
    except Exception:
        parsed = {
            "summary": "Model returned non-JSON; see raw.",
            "raw": content,
            "issues": [],
            "next_steps": [],
        }

    return {
        "repo_path": repo_path,
        "remote_url": remote,
        "static_report": raw_static_report,   # full report; UI filters style as needed
        "llm_review": parsed,
        "project_intent": project_intent,     # <-- return the inferred intent
    }

def apply_changes(repo_path: str, remote_url: str, github_token: Optional[str]) -> Dict[str, Any]:
    return implement_changes(repo_path, remote_url, github_token)
