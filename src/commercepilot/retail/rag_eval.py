import json
from datetime import date
from pathlib import Path
from statistics import mean
from time import perf_counter

from commercepilot.retail.database import connect
from commercepilot.retail.fixtures import content_hash
from commercepilot.retail.knowledge import retrieve


def evaluate_retrieval(
    dsn: str,
    snapshot_id: str,
    as_of: date,
    domains: tuple[str, ...],
    dataset: Path,
) -> dict:
    rows = json.loads(dataset.read_text(encoding="utf-8"))
    if not rows or any(case["domain"] not in domains for case in rows):
        raise ValueError("评测集为空或含未授权领域。")
    with connect(dsn) as conn:
        sources = {
            (row["doc_id"], row["version"]): row
            for row in conn.execute(
                """
                SELECT doc_id, version, source_uri, effective_at
                FROM business.knowledge_documents WHERE snapshot_id = %s
                """,
                (snapshot_id,),
            )
        }
    comparison = {}
    for mode in ("dense", "hybrid"):
        cases = []
        for case in rows:
            expected = set(case["expected"])
            start = perf_counter()
            result = retrieve(
                dsn,
                snapshot_id,
                as_of,
                case["query"],
                domains=(case["domain"],),
                mode=mode,
            )
            elapsed = (perf_counter() - start) * 1000
            ranked = [entry["doc_id"] for entry in result["evidence"]]
            found = next((rank for rank, doc in enumerate(ranked, 1) if doc in expected), None)
            verified = 0
            for entry in result["evidence"]:
                source = sources.get((entry["doc_id"], entry["version"]))
                if (
                    source
                    and source["source_uri"] == entry["source"]
                    and source["effective_at"] <= as_of
                ):
                    verified += 1
            cases.append(
                {
                    "id": case["id"],
                    "ranked": ranked,
                    "eligible": bool(expected),
                    "recall": len(set(ranked) & expected) / len(expected) if expected else None,
                    "rr": (1 / found if found else 0.0) if expected else None,
                    "latency_ms": elapsed,
                    "citations": len(ranked),
                    "verified": verified,
                }
            )
        citations = sum(case["citations"] for case in cases)
        scored = [case for case in cases if case["eligible"]]
        no_answer = [case for case in cases if not case["eligible"]]
        comparison[mode] = {
            "embedding_model": result["embedding_model"],
            "recall_at_5": mean(case["recall"] for case in scored) if scored else None,
            "mrr": mean(case["rr"] for case in scored) if scored else None,
            "mean_latency_ms": mean(case["latency_ms"] for case in cases),
            "citation_accuracy": sum(case["verified"] for case in cases) / citations
            if citations
            else None,
            "no_answer_passes": sum(not case["ranked"] for case in no_answer),
            "cases": cases,
        }
    return {"dataset_hash": content_hash(rows), "case_count": len(rows), "comparison": comparison}
