"""Entrypoint da API: `uv run esteira` sobe em http://localhost:8000."""
from __future__ import annotations

import uvicorn

from .api import app
from .db import init_db


def main() -> None:
    init_db()
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
