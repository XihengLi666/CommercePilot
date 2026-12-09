from commercepilot.retail.research_contracts import ROLES


def _citations(report: dict, sku: str, *, quote: str | None = None) -> list[dict]:
    citations = []
    for probe in report.get("facts", ()):
        for row in probe["items"]:
            if row["sku"] != sku:
                continue
            if quote is not None and row.get("quote_source_id") != quote:
                continue
            if quote is None and "available_qty" not in row:
                continue
            citations.append({"report_id": report["report_id"], "query_id": probe["query_id"]})
    return citations


def reconcile_research(decision: dict, reports: dict[str, dict]) -> None:
    """Annotate engine rejections with independently observed evidence."""
    warnings = decision.setdefault("warnings", [])
    for role in ROLES:
        report = reports.get(role.domain, {})
        if report.get("status") != "ok":
            reason = " ".join(report.get("limitations", ())) or "未收到角色报告。"
            warnings.append(f"{role.name}：{reason} 方案仍须通过冻结快照的硬约束校验。")
    for conflict in decision.get("conflicts", []):
        if not conflict.get("market_match"):
            continue
        sku = conflict["sku"]
        conflict["resolution"] = {
            "action": "reject_market_match",
            "reason": "高需求情景的关键 SKU 缺货率超过上限。",
            "fallback_direction": "hold_regular_price",
            "market_evidence_id": conflict["quote_source_id"],
            "market_research": _citations(
                reports.get("market", {}), sku, quote=conflict["quote_source_id"]
            ),
            "supply_research": _citations(reports.get("supply", {}), sku),
        }
