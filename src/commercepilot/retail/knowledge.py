import os
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from hashlib import sha256
from math import isfinite
from typing import Literal

from openai import OpenAI

from commercepilot.retail.database import connect, read_snapshot
from commercepilot.retail.fixtures import content_hash

DOMAINS = ("business", "market", "marketing", "supply")
Domain = Literal["business", "market", "marketing", "supply"]
RetrievalMode = Literal["dense", "hybrid"]
OFFLINE_MODEL = "offline-zh-ngram-v1"
TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*|[\u3400-\u9fff]+")


def tokens(text: str) -> list[str]:
    terms = []
    for word in TOKEN_RE.findall(text.lower()):
        if word[0].isascii():
            terms.append(word.replace("-", ""))
        else:
            terms.extend(word[i : i + 2] for i in range(len(word) - 1))
    return terms


class Embedder:
    def __init__(self):
        model = os.getenv("COMMERCEPILOT_EMBEDDING_MODEL")
        self.model = model or OFFLINE_MODEL
        self.provider = None
        self.min_score = 0.14
        if model:
            api_key = os.getenv("COMMERCEPILOT_EMBEDDING_API_KEY")
            if not api_key:
                raise ValueError("缺少 COMMERCEPILOT_EMBEDDING_API_KEY。")
            self.min_score = float(os.getenv("COMMERCEPILOT_EMBEDDING_MIN_SCORE", "0.45"))
            if not 0 <= self.min_score <= 1:
                raise ValueError("向量相关性阈值应在 0 到 1 之间。")
            self.provider = OpenAI(
                api_key=api_key,
                base_url=os.getenv("COMMERCEPILOT_EMBEDDING_BASE_URL"),
                timeout=12,
                max_retries=0,
            )

    def encode(self, texts: list[str]) -> list[list[float]]:
        if self.provider:
            result = self.provider.embeddings.create(model=self.model, input=texts)
            return [row.embedding for row in sorted(result.data, key=lambda row: row.index)]
        vectors = []
        for text in texts:
            vector = [0.0] * 384
            for token, count in Counter(tokens(text)).items():
                digest = sha256(token.encode()).digest()
                index = int.from_bytes(digest[:4]) % len(vector)
                vector[index] += count if digest[4] & 1 else -count
            vectors.append(vector)
        return vectors


def _vector(values: list[float]) -> str:
    if not 1 <= len(values) <= 2000 or not all(isfinite(value) for value in values):
        raise ValueError("向量维度无效或包含非有限值。")
    if not any(values):
        raise ValueError("无法索引零向量。")
    return "[" + ",".join(map(str, values)) + "]"


def chunks(title: str, body: str) -> list[str]:
    sections = re.split(r"\n(?=#{1,6}\s)", body.strip())
    result = []
    for section in sections:
        start = 0
        while start < len(section):
            end = min(len(section), start + 650)
            if end < len(section):
                split = max(section.rfind(char, start + 500, end) for char in "\n。！？")
                if split >= 0:
                    end = split + 1
            result.append(f"{title}\n{section[start:end].strip()}")
            if end == len(section):
                break
            start = end - 80
    return result


def ingest_knowledge(dsn: str, snapshot_id: str) -> dict:
    embedder = Embedder()
    with connect(dsn) as conn:
        read_snapshot(conn, snapshot_id)
        docs = conn.execute(
            """
            SELECT doc_id, version, title, body FROM business.knowledge_documents
            WHERE snapshot_id = %s ORDER BY doc_id, version
            """,
            (snapshot_id,),
        ).fetchall()
        rows = [
            (doc, i, text)
            for doc in docs
            for i, text in enumerate(chunks(doc["title"], doc["body"]))
        ]
        for offset in range(0, len(rows), 8):
            batch = rows[offset : offset + 8]
            vectors = embedder.encode([text for _, _, text in batch])
            for (doc, index, text), values in zip(batch, vectors, strict=True):
                conn.execute(
                    """
                    INSERT INTO app.knowledge_chunks
                    (snapshot_id, doc_id, version, chunk_index, embedding_model, body,
                     checksum, lexemes, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, to_tsvector('simple', %s), %s::vector)
                    ON CONFLICT (snapshot_id, doc_id, version, chunk_index, embedding_model)
                    DO UPDATE SET body = EXCLUDED.body, checksum = EXCLUDED.checksum,
                                  lexemes = EXCLUDED.lexemes, embedding = EXCLUDED.embedding
                    """,
                    (
                        snapshot_id,
                        doc["doc_id"],
                        doc["version"],
                        index,
                        embedder.model,
                        text,
                        content_hash(text),
                        " ".join(tokens(text)),
                        _vector(values),
                    ),
                )
    return {"snapshot_id": snapshot_id, "embedding_model": embedder.model, "chunks": len(rows)}


ACTIVE_CHUNKS = """
WITH active_docs AS (
    SELECT DISTINCT ON (doc_id) doc_id, version, domain, source_uri, effective_at
    FROM business.knowledge_documents
    WHERE snapshot_id = %(snapshot)s AND effective_at <= %(as_of)s
    ORDER BY doc_id, version DESC
), candidates AS (
    SELECT d.*, c.chunk_index, c.body, c.embedding, c.lexemes
    FROM active_docs d JOIN app.knowledge_chunks c USING (doc_id, version)
    WHERE c.snapshot_id = %(snapshot)s AND c.embedding_model = %(model)s
      AND d.domain = ANY(%(domains)s) AND (c.owner_id IS NULL OR c.owner_id = %(owner)s)
)
"""


def retrieve(
    dsn: str,
    snapshot_id: str,
    as_of: date,
    query: str,
    *,
    domains: tuple[str, ...],
    owner: str | None = None,
    top_k: int = 5,
    mode: RetrievalMode = "hybrid",
) -> dict:
    query_terms = sorted(set(tokens(query)))
    embedder = Embedder()
    dense, sparse = [], []
    with connect(dsn) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if as_of > read_snapshot(conn, snapshot_id)["as_of"]:
            raise ValueError("检索日期不可晚于冻结快照。")
        # 向量和全文查询基于同一候选集，按冻结快照、有效日、知识领域和会话身份过滤。
        params = {
            "snapshot": snapshot_id,
            "as_of": as_of,
            "model": embedder.model,
            "domains": list(domains),
            "owner": owner,
        }
        if (
            query_terms
            and conn.execute(ACTIVE_CHUNKS + "SELECT 1 FROM candidates LIMIT 1", params).fetchone()
        ):
            values = embedder.encode([query])[0]
            if any(values):
                params["vector"] = _vector(values)
                params["min_score"] = embedder.min_score
                dense = conn.execute(
                    ACTIVE_CHUNKS
                    + """
                    SELECT doc_id, version, domain, source_uri, effective_at, chunk_index, body,
                           1 - (embedding <=> %(vector)s::vector) AS score
                    FROM candidates
                    WHERE 1 - (embedding <=> %(vector)s::vector) >= %(min_score)s
                    ORDER BY score DESC, doc_id, chunk_index LIMIT 20
                    """,
                    params,
                ).fetchall()
            if mode == "hybrid":
                params["query"] = " | ".join(query_terms)
                sparse = conn.execute(
                    ACTIVE_CHUNKS
                    + """
                    SELECT doc_id, version, domain, source_uri, effective_at, chunk_index, body,
                           ts_rank_cd(lexemes, q) AS score
                    FROM candidates, to_tsquery('simple', %(query)s) q
                    WHERE lexemes @@ q ORDER BY score DESC, doc_id, chunk_index LIMIT 20
                    """,
                    params,
                ).fetchall()
    return {
        "embedding_model": embedder.model,
        "mode": mode,
        "evidence": fuse(dense, sparse, top_k, mode),
    }


def fuse(dense: list[dict], sparse: list[dict], top_k: int, mode: RetrievalMode) -> list[dict]:
    scores = Counter()
    entries = {}
    for ranking in (dense, sparse):
        for rank, row in enumerate(ranking, 1):
            key = f"{row['doc_id']}:v{row['version']}:{row['chunk_index']}"
            # 混合检索用倒数排名叠加信号，避免把量纲不同的向量相似度和全文分数直接相加。
            scores[key] += 1 / (60 + rank) if mode == "hybrid" else row["score"]
            entries[key] = row
    return [
        {
            "id": key,
            "doc_id": entries[key]["doc_id"],
            "version": entries[key]["version"],
            "domain": entries[key]["domain"],
            "source": entries[key]["source_uri"],
            "effective_at": entries[key]["effective_at"],
            "excerpt": entries[key]["body"],
            "score": round(scores[key], 8),
        }
        for key in sorted(entries, key=lambda key: (-scores[key], key))[:top_k]
    ]


def policy_conflicts(
    dsn: str, snapshot_id: str, as_of: date, policy: dict, *, owner: str | None = None,
) -> list[dict]:
    """Compare supported explicit policy clauses without executing document text."""
    patterns = (
        (
            "sku_min_margin_bps",
            r"(?:最低\s*SKU\s*毛利率|最低单品毛利率)\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*%",
            100,
        ),
        ("max_campaign_days", r"(?:最长活动天数|活动天数上限)\s*(?:为|[:：])?\s*(\d+)\s*天", 1),
    )
    with connect(dsn) as conn:
        rows = conn.execute(
            """
            SELECT * FROM (
                SELECT DISTINCT ON (doc_id) doc_id, version, domain, body, source_uri
                FROM business.knowledge_documents
                WHERE snapshot_id = %s AND effective_at <= %s
                ORDER BY doc_id, version DESC
            ) active WHERE domain = 'marketing' AND NOT EXISTS (
                SELECT 1 FROM app.knowledge_chunks c
                WHERE c.snapshot_id = %s AND c.doc_id = active.doc_id AND c.version = active.version
                  AND c.owner_id IS NOT NULL AND c.owner_id IS DISTINCT FROM %s
            ) ORDER BY doc_id
            """,
            (snapshot_id, as_of, snapshot_id, owner),
        ).fetchall()
    conflicts = []
    for row in rows:
        for field, pattern, scale in patterns:
            for match in re.finditer(pattern, row["body"], re.IGNORECASE):
                if Decimal(match[1]) * scale != policy[field]:
                    conflicts.append(
                        {
                            "doc_id": row["doc_id"],
                            "version": row["version"],
                            "source": row["source_uri"],
                            "field": field,
                            "document_claim": match[0],
                            "policy_value": policy[field],
                        }
                    )
    return conflicts
