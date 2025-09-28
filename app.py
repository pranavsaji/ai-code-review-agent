# app.py
import os
import json
import tempfile
import csv
import gradio as gr

from agent.orchestrator import analyze_repo, apply_changes
from agent.tools.repo_loader import is_github_url
from config import GITHUB_TOKEN

# session_key -> {"repo_path":..., "remote_url":..., "review":..., "static_report":..., "project_intent":...}
state_store = {}

# -------------------------- Style/format filtering ---------------------------

_STYLE_KEYWORDS = {
    "line too long",
    "line length",
    "pep8",
    "imports not at top",
    "module level import not at top of file",
    "blank line",
    "whitespace",
    "trailing spaces",
    "indentation",
    "naming convention",
    "formatting",
}

# flake8 code families that are formatting-only (drop them when hide_style=True)
_STYLE_CODES = {
    "E1", "E2", "E3", "E5", "W2", "W3",
    "E501", "E302", "E303", "E305", "E402", "W291", "W293",
}

def _looks_style_issue(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in _STYLE_KEYWORDS)

def _line_contains_style_code(line: str) -> bool:
    parts = line.split()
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

def _filter_llm_issues(issues, hide_style: bool):
    if not hide_style:
        return issues or []
    filtered = []
    for it in issues or []:
        title = f"{it.get('title','')}"
        detail = f"{it.get('detail','')}"
        if _looks_style_issue(title) or _looks_style_issue(detail):
            continue
        filtered.append(it)
    return filtered

def _filter_static_report(static_report: dict, hide_style: bool):
    if not hide_style or not static_report:
        return static_report or {}
    out = {}
    for tool, body in (static_report or {}).items():
        if str(tool).lower() == "flake8":
            continue
        if isinstance(body, str):
            lines = body.splitlines()
            keep = [ln for ln in lines if not _line_contains_style_code(ln)]
            out[tool] = "\n".join(keep).strip()
        else:
            out[tool] = body
    return out

# --------------------------- Report rendering --------------------------------

def _render_review_md(url_or_path: str, review: dict, static_report: dict, project_intent: dict | None):
    md = f"# Code Review Report — {url_or_path}\n\n"
    md += f"_Generated: {os.getenv('TZ','UTC')}_\n\n"

    # Project Intent (inferred)
    if project_intent:
        md += "## Project Intent (inferred)\n"
        md += (project_intent.get("summary") or "n/a") + "\n\n"
        kf = project_intent.get("key_features") or []
        if kf:
            md += "**Key features:**\n"
            for x in kf[:10]:
                md += f"- {x}\n"
            md += "\n"
        eps = project_intent.get("entrypoints") or []
        if eps:
            md += "**Entrypoints:**\n"
            for x in eps[:10]:
                md += f"- {x}\n"
            md += "\n"
        io = project_intent.get("inputs_outputs") or []
        if io:
            md += "**Inputs/Outputs:**\n"
            for x in io[:10]:
                md += f"- {x}\n"
            md += "\n"

    # Executive summary
    md += "## Executive Summary\n"
    md += (review.get("summary") or "No summary from reviewer.") + "\n\n"

    # Findings prioritized
    issues = review.get("issues", [])
    if issues:
        order = {"high": 0, "medium": 1, "low": 2}
        issues_sorted = sorted(issues, key=lambda i: order.get(str(i.get("priority", "low")).lower(), 3))
        md += "## Findings (Prioritized)\n"
        for it in issues_sorted:
            prio = str(it.get("priority", "Unknown")).title()
            title = it.get("title", "(untitled)")
            md += f"### {prio} — {title}\n"
            if it.get("detail"):
                md += f"{it['detail']}\n\n"
            if it.get("files"):
                md += f"**Where:** {', '.join(it['files'])}\n\n"
            if it.get("suggestion"):
                md += f"**Suggested fix:** {it['suggestion']}\n\n"
            if it.get("exact_fixes"):
                md += "**Exact fixes:**\n"
                for fx in it["exact_fixes"]:
                    md += f"- `{fx.get('file')}`:{fx.get('line')} — patch:\n"
                    patch = (fx.get("patch") or "").strip()
                    if patch:
                        md += f"```diff\n{patch[:4000]}\n```\n"
                md += "\n"
    else:
        md += "## Findings\n_No significant non-style issues identified._\n\n"

    # Next steps
    steps = review.get("next_steps", [])
    if steps:
        md += "## Next Steps\n"
        for s in steps:
            md += f"- {s}\n"
        md += "\n"

    # Static analysis excerpts (non-style)
    if static_report:
        md += "## Static Analysis (non-style)\n"
        for k, v in static_report.items():
            md += f"**{k}**\n"
            md += "```\n" + (v or "").strip()[:4000] + "\n```\n\n"

    return md

def _build_download(session_key: str, kind: str = "md"):
    rec = state_store.get(session_key)
    if not rec:
        return None

    review = rec.get("review", {}) or {}
    static_report = rec.get("static_report", {}) or {}
    project_intent = rec.get("project_intent") or {}
    url = rec.get("remote_url") or rec.get("repo_path") or "repository"

    if kind == "md":
        body = _render_review_md(url, review, static_report, project_intent)
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".md")
        with open(tmp.name, "w", encoding="utf-8") as f:
            f.write(body)
        return tmp.name

    rows = []
    for it in review.get("issues", []):
        rows.append([
            str(it.get("priority", "")).title(),
            (it.get("title", "") or "").replace(",", " "),
            "|".join(it.get("files", [])),
        ])
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".csv")
    with open(tmp.name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["priority", "title", "files"])
        for r in rows:
            w.writerow(r)
    return tmp.name

# ------------------------------ Gradio callbacks -----------------------------

def do_analyze(input_type, github_url, local_path, zip_file, hide_style):
    try:
        src = None
        zpath = None

        if input_type == "GitHub URL":
            if not github_url or not is_github_url(github_url):
                return "Please provide a valid GitHub URL.", "", "", "", ""
            src = github_url
        elif input_type == "Local path":
            if not local_path:
                return "Provide a local path.", "", "", "", ""
            src = local_path
        elif input_type == "Zip upload":
            if zip_file is None:
                return "Upload a zip.", "", "", "", ""
            zpath = zip_file

        # Ask orchestrator to ignore style when hide_style=True
        result = analyze_repo(src or "", zpath, functional_only=hide_style)

        key = os.urandom(8).hex()
        state_store[key] = {
            "repo_path": result.get("repo_path"),
            "remote_url": result.get("remote_url"),
            "review": result.get("llm_review") or {},
            "static_report": result.get("static_report") or {},
            "project_intent": result.get("project_intent") or {},
        }

        raw_review = state_store[key]["review"]
        raw_stat = state_store[key]["static_report"]

        review = dict(raw_review) if raw_review else {}
        review["issues"] = _filter_llm_issues(review.get("issues"), hide_style)
        static_filtered = _filter_static_report(raw_stat, hide_style)

        state_store[key]["review"] = review
        state_store[key]["static_report"] = static_filtered

        url_or_path = result.get("remote_url") or result.get("repo_path") or "repository"
        review_md = _render_review_md(url_or_path, review, static_filtered, state_store[key]["project_intent"])

        status = "Analysis complete ✅"
        if hide_style:
            status += " — style/format warnings hidden."

        static_md = ""
        if static_filtered:
            static_md += "### Static Analysis (non-style excerpts)\n"
            for k, v in static_filtered.items():
                head = (v or "").strip().splitlines()[:30]
                snippet = "\n".join(head)
                static_md += f"**{k}**\n```\n{snippet}\n```\n\n"

        return status, review_md, static_md, key, (result.get("remote_url") or "")

    except Exception as e:
        return f"Error: {e}", "", "", "", ""

def do_apply(session_key, allow_changes, base_branch):
    if not session_key or session_key not in state_store:
        return "Run an analysis first."
    if not allow_changes:
        return "Permission not granted. No changes were made."

    repo_path = state_store[session_key]["repo_path"]
    remote_url = state_store[session_key]["remote_url"]
    out = apply_changes(repo_path, remote_url, GITHUB_TOKEN or None)

    md = "### Change Implementation\n"
    md += f"**Branch:** {out.get('branch')}\n\n"
    md += "#### Tool outputs\n"
    for k, v in (out.get("tools_output") or {}).items():
        md += f"**{k}**\n```\n{(v or '').strip()[:4000]}\n```\n"
    if out.get("pr_url"):
        md += f"\n**Pull Request:** {out['pr_url']}\n"
    else:
        md += "\n_No PR created (likely missing push perms or token)._\n"
    return md

def do_build_md(session_key):
    return _build_download(session_key, "md")

def do_build_csv(session_key):
    return _build_download(session_key, "csv")

# ----------------------------------- UI -------------------------------------

with gr.Blocks(title="AI Code Review Agent", analytics_enabled=False) as demo:
    gr.Markdown(
        "# 🧠 AI Code Review Agent\n"
        "Upload a repo (GitHub/local/zip), get a prioritized review with exact line targets, "
        "and optionally apply safe fixes. You can also download a Markdown + CSV report."
    )

    with gr.Tab("Analyze"):
        with gr.Row():
            input_type = gr.Radio(
                choices=["GitHub URL", "Local path", "Zip upload"],
                value="GitHub URL",
                label="Source Type",
            )
            hide_style = gr.Checkbox(label="Hide style/format warnings", value=True)

        github_url = gr.Textbox(label="GitHub URL (public or where you have access)")
        local_path = gr.Textbox(label="Local path")
        zip_file = gr.File(label="Upload zip", file_types=[".zip"])

        analyze_btn = gr.Button("Analyze")

        with gr.Row():
            status = gr.Markdown()
        review_md = gr.Markdown()
        static_md = gr.Markdown()

        with gr.Row():
            session_key = gr.Textbox(label="Session Key", interactive=False)
            repo_label = gr.Textbox(label="Analyzed URL/Path", interactive=False)

        with gr.Row():
            build_md_btn = gr.Button("⬇️ Build Markdown Report")
            build_csv_btn = gr.Button("⬇️ Build Findings (CSV)")
        with gr.Row():
            md_file = gr.File(label="Markdown report", interactive=False)
            csv_file = gr.File(label="Findings CSV", interactive=False)

        analyze_btn.click(
            do_analyze,
            inputs=[input_type, github_url, local_path, zip_file, hide_style],
            outputs=[status, review_md, static_md, session_key, repo_label],
        )

        build_md_btn.click(do_build_md, inputs=[session_key], outputs=[md_file])
        build_csv_btn.click(do_build_csv, inputs=[session_key], outputs=[csv_file])

    with gr.Tab("Apply Fixes"):
        gr.Markdown(
            "**Optional:** Allow the agent to apply safe fixes (format/imports), "
            "commit to a branch, and open a PR if permitted."
        )
        sess_in = gr.Textbox(label="Paste Session Key from Analyze tab")
        allow_changes = gr.Checkbox(label="I grant permission to apply safe fixes", value=False)
        base_branch = gr.Textbox(label="Base branch (for PR)", value="main")
        apply_btn = gr.Button("Apply Changes")
        impl_md = gr.Markdown()

        apply_btn.click(do_apply, inputs=[sess_in, allow_changes, base_branch], outputs=[impl_md])

if __name__ == "__main__":
    demo.launch(
        server_name="127.0.0.1",  # loopback to avoid proxy/localhost access errors
        server_port=7863,
        share=True,
        inbrowser=False,
        show_api=False,  # prevents schema generation (fixes bool-iterable crash)
    )
