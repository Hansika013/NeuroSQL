import json
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from typing import Dict, Any, List

_schema_store: Dict[int, Dict] = {}
_vectorizers: Dict[int, TfidfVectorizer] = {}
_vectors: Dict[int, Any] = {}
_chunks: Dict[int, List[str]] = {}

def build_schema_index(connection_id: int, schema: Dict[str, Any]):
    chunks = []
    for table, info in schema.items():
        col_descriptions = ", ".join(
            f"{c['name']} ({c['type']})" for c in info["columns"]
        )
        pk_str = ", ".join(info.get("primary_keys", []))
        fk_str = "; ".join(
            f"{fk['columns']} -> {fk['referred_table']}({fk['referred_columns']})"
            for fk in info.get("foreign_keys", [])
        )
        chunk = f"Table: {table}. Columns: {col_descriptions}."
        if pk_str:
            chunk += f" Primary keys: {pk_str}."
        if fk_str:
            chunk += f" Foreign keys: {fk_str}."
        chunks.append(chunk)

    _schema_store[connection_id] = schema
    _chunks[connection_id] = chunks

    _vectorizers.pop(connection_id, None)
    _vectors.pop(connection_id, None)
    if chunks:
        # A one-table schema, or one whose identifiers are all stop-words, makes
        # the default vectorizer raise "empty vocabulary"; fall back to the
        # plain chunk list rather than losing the schema entirely.
        try:
            vectorizer = TfidfVectorizer(token_pattern=r"(?u)\w+", stop_words=None)
            vectors = vectorizer.fit_transform(chunks)
        except ValueError:
            return
        _vectorizers[connection_id] = vectorizer
        _vectors[connection_id] = vectors


def drop_schema_index(connection_id: int):
    """Forget a connection's cached schema (on delete/edit/disconnect)."""
    for store in (_schema_store, _chunks, _vectorizers, _vectors):
        store.pop(connection_id, None)


def has_schema_index(connection_id: int) -> bool:
    return bool(_chunks.get(connection_id))

def retrieve_relevant_schema(connection_id: int, question: str, top_k: int = 5) -> str:
    if connection_id not in _chunks or not _chunks[connection_id]:
        return ""
    vectorizer = _vectorizers.get(connection_id)
    vectors = _vectors.get(connection_id)
    if vectorizer is None or vectors is None:
        return "\n".join(_chunks[connection_id])
    q_vec = vectorizer.transform([question])
    scores = cosine_similarity(q_vec, vectors).flatten()
    top_indices = scores.argsort()[-top_k:][::-1]
    relevant = [_chunks[connection_id][i] for i in top_indices if scores[i] > 0]
    if not relevant:
        relevant = _chunks[connection_id][:top_k]
    return "\n".join(relevant)

def get_full_schema(connection_id: int) -> Dict[str, Any]:
    return _schema_store.get(connection_id, {})
