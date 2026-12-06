import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from unicodedata import normalize

from pydantic import BaseModel

from commercepilot.catalog import Product

Category = Literal["laptop", "workstation", "accessory"]
SKU = re.compile(r"(?<![a-z0-9])([a-z]{2,10})\s*-\s*(\d{3})(?![a-z0-9])", re.I)
NUMBER = r"(?<![\d.])\d+(?:\.\d{1,2})?(?![\d.])"
CURRENCY = re.compile(rf"(?P<amount>{NUMBER})\s*(?P<scale>万)?\s*(?:元|块|人民币)")
BUDGET = re.compile(
    rf"(?:预算|上限|不超过|低于|小于|最多)[\s:：¥￥]*({NUMBER})\s*(万)?"
    rf"|({NUMBER})\s*(万)?\s*(?:以内|以下|封顶)"
    rf"|[¥￥]\s*({NUMBER})\s*(万)?"
)
MEMORY = re.compile(r"(?<!\d)(\d+)\s*g(?:b)?(?![a-z0-9])", re.I)
SCOPE = re.compile(
    r"交[付期货]|到货|发货|询价|报价|下单|库存|采购方案|供应商|"
    r"(?:[1-9]\d+|[2-9]|[两二三四五六七八九十几多])\s*(?:台|套)"
)
CATEGORY_TERMS = {
    "laptop": re.compile(r"笔记本|编程本|便携电脑|laptop", re.I),
    "workstation": re.compile(r"工作站|台式|开发工位|塔式|workstation|desktop", re.I),
    "accessory": re.compile(r"外设|配件|键盘|鼠标|显示器|accessor", re.I),
}


@dataclass(frozen=True)
class CatalogQuery:
    skus: tuple[str, ...]
    category: Category | None
    budget_cents: int | None
    min_ram_gb: int
    min_vram_gb: int
    cuda_required: bool
    cuda_excluded: bool
    programming: bool
    clarification: str | None

    @property
    def can_search(self) -> bool:
        return any(
            (
                self.category,
                self.budget_cents is not None,
                self.min_ram_gb,
                self.min_vram_gb,
                self.cuda_required,
                self.cuda_excluded,
                self.programming,
            )
        )


class CatalogMatch(BaseModel):
    product: Product
    reference_price_cents: int | None


def _budget_cents(text: str) -> tuple[int | None, bool]:
    amounts = [(m["amount"], m["scale"]) for m in CURRENCY.finditer(text)]
    if not amounts:
        for match in BUDGET.finditer(text):
            first, second, third = match.groups()[:2], match.groups()[2:4], match.groups()[4:6]
            number, scale = next(pair for pair in (first, second, third) if pair[0])
            amounts.append((number, scale))
    values = {int(Decimal(amount) * (1_000_000 if scale else 100)) for amount, scale in amounts}
    if len(values) != 1:
        return None, bool(values)
    ceiling = values.pop()
    if re.search(r"低于|小于|少于|不到|未满", text):
        ceiling -= 1
    return ceiling, False


def parse_query(message: str) -> CatalogQuery:
    text = normalize("NFKC", message).lower()
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    skus = tuple(
        dict.fromkeys(f"{prefix.upper()}-{number}" for prefix, number in SKU.findall(text))
    )
    categories = [category for category, matcher in CATEGORY_TERMS.items() if matcher.search(text)]
    budget, many_budgets = _budget_cents(text)
    ram = vram = 0
    for match in MEMORY.finditer(text):
        before = text[: match.start()]
        after = text[match.end() :]
        value = int(match[1])
        if re.match(r"\s*(?:显存|vram)", after) or re.search(
            r"(?:显存|vram)\s*(?:≥|>=|至少|不低于|不少于|最少|要求|为|要|大于|超过|:)*\s*$",
            before,
        ):
            vram = max(vram, value)
        else:
            ram = max(ram, value)
    cuda_excluded = bool(re.search(r"(?:不支持|没有|排除|非)\s*cuda", text))
    cuda_optional = bool(re.search(r"(?:无需|不需要|不用|不要求)\s*(?:支持)?\s*cuda", text))
    cuda_required = "cuda" in text and not (cuda_excluded or cuda_optional)
    clarification = None
    if SCOPE.search(text):
        clarification = (
            "这一步支持单件商品选型和规格查询。请提供一个 SKU，或告诉我设备类型和单台预算。"
        )
    elif many_budgets or re.search(r"(?:到|至|~|～|-)\s*\d+(?:\.\d+)?\s*(?:万\s*)?(?:元|块)", text):
        clarification = "请给出一个单台预算上限，例如“3000 元以内”。"
    elif re.search(r"(?:内存|显存)\s*(?:最多|不超过|小于|等于)|(?:只要|恰好)\s*\d+\s*g", text):
        clarification = "请给出最低内存或显存要求，例如“内存至少 32 GB”。"
    elif len(skus) > 4:
        clarification = "一次最多查询 4 个 SKU，请缩小范围。"
    elif len(categories) > 1 and not skus:
        clarification = "请先选一种设备类型，例如笔记本或工作站。"
    return CatalogQuery(
        skus=skus,
        category=categories[0] if len(categories) == 1 else None,
        budget_cents=budget,
        min_ram_gb=ram,
        min_vram_gb=vram,
        cuda_required=cuda_required,
        cuda_excluded=cuda_excluded,
        programming=bool(re.search(r"编程|开发|写代码|容器|coding|programming", text)),
        clarification=clarification,
    )


def match_catalog(
    products: list[Product],
    prices: dict[str, int],
    query: CatalogQuery,
    suggested_category: Category | None = None,
) -> list[CatalogMatch]:
    category = query.category or (suggested_category if not query.skus else None)
    matches = []
    for product in products:
        price = prices.get(product.sku)
        if query.skus and product.sku not in query.skus:
            continue
        if category and product.category != category:
            continue
        if query.budget_cents is not None and (price is None or price > query.budget_cents):
            continue
        if product.ram_gb < query.min_ram_gb or product.vram_gb < query.min_vram_gb:
            continue
        if (query.cuda_required and not product.cuda) or (query.cuda_excluded and product.cuda):
            continue
        matches.append(CatalogMatch(product=product, reference_price_cents=price))
    if query.skus:
        return sorted(matches, key=lambda match: query.skus.index(match.product.sku))
    if query.programming and query.min_ram_gb < 16:
        return sorted(matches, key=lambda match: (match.product.ram_gb < 16, _price_order(match)))[
            :6
        ]
    return sorted(matches, key=_price_order)[:6]


def _price_order(match: CatalogMatch) -> tuple[bool, int, str]:
    price = match.reference_price_cents
    return (price is None, price or 0, match.product.sku)
