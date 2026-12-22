"""Cliente MCP do diretório da Nimbus (consulta via servidor MCP, nunca o JSON).

Usa o protocolo MCP (lib `mcp`) contra `http://localhost:8765/mcp`, expondo as
ferramentas `listar_times`, `consultar_time`, `listar_cargos` e
`consultar_colaborador`. Cada chamada deixa uma linha em
`var/diretorio-consultas.log` (lado do servidor), que é a evidência de que o
diretório foi consultado pelo MCP e não pela leitura direta de `diretorio.json`.
"""
from __future__ import annotations

import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from .config import DIRETORIO_MCP_URL


async def _call_tool(nome: str, argumentos: dict[str, Any] | None = None) -> dict[str, Any]:
    """Chama uma ferramenta MCP e devolve o conteúdo JSON parseado."""
    async with streamablehttp_client(DIRETORIO_MCP_URL) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            resultado = await session.call_tool(nome, argumentos or {})
    texto = "".join(part.text for part in resultado.content if getattr(part, "text", None))
    return json.loads(texto) if texto else {}


async def listar_times() -> dict[str, Any]:
    return await _call_tool("listar_times", {})


async def consultar_time(nome_ou_id: str) -> dict[str, Any]:
    return await _call_tool("consultar_time", {"nome_ou_id": nome_ou_id})


async def listar_cargos() -> dict[str, Any]:
    return await _call_tool("listar_cargos", {})


async def consultar_colaborador(nome_ou_email: str) -> dict[str, Any]:
    return await _call_tool("consultar_colaborador", {"nome_ou_email": nome_ou_email})
