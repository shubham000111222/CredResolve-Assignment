"""Re-index the knowledge base: `python -m scripts.reindex_kb` / `make index`."""

from __future__ import annotations

import logging
import sys

from app.db.session import create_all
from app.observability import configure_logging
from app.rag.indexer import reindex


def main() -> int:
    configure_logging()
    create_all()
    stats = reindex()
    print(
        f"Indexed {stats['chunks']} chunks from {stats['documents']} documents "
        f"using {stats['embedder']}"
    )
    logging.getLogger(__name__).info("reindex_done", extra={"extra_fields": stats})
    return 0


if __name__ == "__main__":
    sys.exit(main())
