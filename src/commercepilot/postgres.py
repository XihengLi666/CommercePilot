from dataclasses import dataclass

import psycopg
from psycopg.rows import dict_row

from commercepilot.catalog import Product, PublicFixtures


@dataclass(frozen=True)
class PostgresCatalog:
    host: str

    def connect(self):
        return psycopg.connect(
            host=self.host,
            dbname="commercepilot",
            user="commercepilot",
            connect_timeout=3,
            row_factory=dict_row,
        )

    def seed(self, fixtures: PublicFixtures) -> None:
        with self.connect() as connection, connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO catalog_product
                    (sku, name, category, ram_gb, vram_gb, cuda, cpu, gpu,
                     description, spec_version, synthetic)
                VALUES (%(sku)s, %(name)s, %(category)s, %(ram_gb)s, %(vram_gb)s, %(cuda)s,
                        %(cpu)s, %(gpu)s, %(description)s, %(spec_version)s, %(synthetic)s)
                ON CONFLICT (sku) DO NOTHING
                """,
                [product.model_dump() for product in fixtures.products],
            )
            cursor.executemany(
                """
                INSERT INTO knowledge_document
                    (doc_id, title, body, source_uri, version, checksum, synthetic)
                VALUES (%(doc_id)s, %(title)s, %(body)s, %(source_uri)s, %(version)s,
                        %(checksum)s, %(synthetic)s)
                ON CONFLICT (doc_id, version) DO NOTHING
                """,
                [document.model_dump() for document in fixtures.documents],
            )

    def counts(self) -> tuple[int, int]:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                SELECT (SELECT count(*) FROM catalog_product) AS products,
                       (SELECT count(*) FROM knowledge_document) AS documents
                WHERE EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')
                """
            )
            row = cursor.fetchone()
            if row is None:
                raise RuntimeError("PostgreSQL extension vector is missing")
            return row["products"], row["documents"]

    def products(self, limit: int | None = None) -> list[Product]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM catalog_product ORDER BY sku LIMIT %s", (limit,)
            ).fetchall()
        return [Product.model_validate(row) for row in rows]

    def product(self, sku: str) -> Product | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM catalog_product WHERE sku = %s", (sku,)
            ).fetchone()
        return Product.model_validate(row) if row else None
