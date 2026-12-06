from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter


class Product(BaseModel):
    sku: Annotated[str, Field(pattern=r"^[A-Z]+-[0-9]{3}$")]
    name: str
    category: Literal["laptop", "workstation", "accessory"]
    ram_gb: Annotated[int, Field(ge=0)]
    vram_gb: Annotated[int, Field(ge=0)]
    cuda: bool
    cpu: str
    gpu: str
    description: str
    spec_version: Annotated[int, Field(ge=1)]
    synthetic: Literal[True]


class KnowledgeDocument(BaseModel):
    doc_id: str
    title: str
    body: str
    source_uri: str
    version: int
    checksum: str
    synthetic: Literal[True]


@dataclass(frozen=True)
class PublicFixtures:
    products: list[Product]
    documents: list[KnowledgeDocument]
    reference_prices: dict[str, int]


def load_fixtures(directory: Path) -> PublicFixtures:
    products = TypeAdapter(list[Product]).validate_json((directory / "catalog.json").read_bytes())
    if not products or len({product.sku for product in products}) != len(products):
        raise ValueError("Expected a nonempty catalog with unique SKUs")

    prices = TypeAdapter(dict[str, Annotated[int, Field(gt=0, strict=True)]]).validate_json(
        (directory / "reference_prices.json").read_bytes()
    )
    if set(prices) != {product.sku for product in products}:
        raise ValueError("Expected exactly one reference price per fixture SKU")

    documents = []
    for path in sorted((directory / "knowledge").glob("*.md")):
        content = path.read_bytes()
        heading, _, body = content.decode("utf-8").partition("\n")
        if not heading.startswith("# ") or not body.strip():
            raise ValueError(f"Knowledge fixture needs a title and content: {path.name}")
        documents.append(
            KnowledgeDocument(
                doc_id=path.stem,
                title=heading.removeprefix("# ").strip(),
                body=body.strip(),
                source_uri=f"fixture://knowledge/{path.name}",
                version=1,
                checksum=sha256(content).hexdigest(),
                synthetic=True,
            )
        )
    if not documents:
        raise ValueError("Expected at least one knowledge fixture")
    return PublicFixtures(sorted(products, key=lambda product: product.sku), documents, prices)
