"""Extract live PostgreSQL twin schema catalog, FK join graph, and Vietnamese glossary."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.schema_catalog import extract_postgres_catalog  # noqa: E402


def main() -> int:
    METADATA_DIR.mkdir(parents=True, exist_ok=True)

    catalog = extract_postgres_catalog()
    catalog_path = METADATA_DIR / "schema_catalog.json"
    catalog.to_json(catalog_path)

    fk_graph = ForeignKeyGraph.from_catalog(catalog)
    fk_path = METADATA_DIR / "fk_graph.json"
    fk_graph.to_json(fk_path)

    glossary = BusinessGlossary()
    glossary_path = METADATA_DIR / "business_glossary.json"
    glossary.to_json(glossary_path)

    summary = {
        "schema_catalog": str(catalog_path),
        "fk_graph": str(fk_path),
        "business_glossary": str(glossary_path),
        "audit_summary": catalog.audit_summary,
        "fk_summary": fk_graph.summary(),
        "glossary_terms": len(glossary.entries),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
