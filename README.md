# AI Code Review Agent

A LangChain + OpenAI powered agent that:
- Analyzes code (GitHub URL, local path, or uploaded zip)
- Produces a JSON-structured review with **priority** levels and **actionable suggestions**
- Optionally applies **safe fixes** (black/isort) and opens a **GitHub PR**

## Setup

1. **Python**
   ```bash
   pyenv local 3.11.9   # or your preferred 3.10/3.11
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
