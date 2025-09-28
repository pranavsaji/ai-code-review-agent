import os
from dotenv import load_dotenv

load_dotenv()

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")

# Safety knobs
MAX_FILES = int(os.getenv("MAX_FILES", "1200"))          # hard cap for indexing
MAX_BYTES = int(os.getenv("MAX_BYTES", str(20_000_000))) # 20MB cap
ALLOWED_EXTS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rb", ".rs",
    ".php", ".c", ".h", ".cpp", ".hpp", ".cs", ".swift", ".kt", ".scala",
    ".json", ".yml", ".yaml", ".toml", ".md", ".sql", ".sh", ".ps1"
}