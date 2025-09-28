# agent/tools/code_indexer.py
import os
from pathlib import Path
from typing import Dict, List, Tuple
from langchain_openai import OpenAIEmbeddings
from langchain_community.vectorstores import FAISS

from langchain_core.documents import Document

from config import ALLOWED_EXTS, EMBED_MODEL, MAX_FILES, MAX_BYTES

def list_code_files(root: str) -> List[Path]:
    files = []
    total_bytes = 0
    for p in Path(root).rglob("*"):
        if p.is_file() and p.suffix.lower() in ALLOWED_EXTS:
            try:
                size = p.stat().st_size
            except OSError:
                continue
            total_bytes += size
            if total_bytes > MAX_BYTES:
                break
            files.append(p)
            if len(files) >= MAX_FILES:
                break
    return files

def load_documents(root: str) -> Tuple[List[Document], Dict[str, str]]:
    docs = []
    text_by_path = {}
    for p in list_code_files(root):
        try:
            text = p.read_text(errors="ignore")
        except Exception:
            continue
        text_by_path[str(p)] = text
        for i, ch in enumerate(_chunk_text(text, chunk_size=1500, overlap=200)):
            docs.append(Document(page_content=ch, metadata={"path": str(p), "chunk": i}))
    return docs, text_by_path

def _chunk_text(t: str, chunk_size=1500, overlap=200):
    out, i, n = [], 0, len(t)
    while i < n:
        out.append(t[i:i+chunk_size])
        i += chunk_size - overlap
    return out

def build_vector_index(docs: List[Document]) -> FAISS:
    embeddings = OpenAIEmbeddings(model=EMBED_MODEL)
    return FAISS.from_documents(docs, embeddings)
