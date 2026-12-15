"""(Re-)index the knowledge base into pgvector.   Run from backend:  python -m scripts.index_kb"""
from app.db import init_db
from app.rag.store import index_knowledge_base

if __name__ == "__main__":
    init_db()
    print(index_knowledge_base())