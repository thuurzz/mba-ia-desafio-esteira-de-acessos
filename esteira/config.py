"""Configuração da esteira, lida de variáveis de ambiente (via .env)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "dados"
CAMINHO_POLITICA = DADOS / "politica.json"

NIMBUS_SISTEMAS_URL = os.environ.get("NIMBUS_SISTEMAS_URL", "http://localhost:8100")
DIRETORIO_MCP_URL = os.environ.get("DIRETORIO_MCP_URL", "http://localhost:8765/mcp")

DB_PATH = os.environ.get("ESTEIRA_DB_PATH", str(RAIZ / "var" / "esteira.db"))
SESSOES_DB_PATH = os.environ.get(
    "ESTEIRA_SESSOES_DB_PATH", str(RAIZ / "var" / "sessoes.db")
)

# A chave do Gemini é lida pelo google-genai de GOOGLE_API_KEY (via .env).
