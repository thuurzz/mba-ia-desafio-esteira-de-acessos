"""Agente que interpreta o pedido do RH (LlmAgent + MCP + output_schema).

O agente lê o texto livre e produz um `PedidoEstruturado` com os valores
canônicos (ids), consultando o diretório **pelo servidor MCP**. Campo ausente
no texto ou inexistente no diretório vira `null` — quem pergunta e resolve é o
nó de código `validar`. O agente NÃO escolhe acesso; a política decide em código.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from google.adk.agents.llm_agent import LlmAgent
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams

from .config import DIRETORIO_MCP_URL

MODELO = "gemini-3.5-flash"


class PedidoEstruturado(BaseModel):
    """Saída estruturada do agente, com valores canônicos (ids) do diretório."""

    tipo: str = Field(description="admissao ou desligamento")
    pessoa: str | None = Field(default=None, description="nome completo da pessoa")
    time: str | None = Field(default=None, description="id canônico do time")
    cargo: str | None = Field(default=None, description="id canônico do cargo")
    nivel: str | None = Field(default=None, description="junior, pleno ou senior")


_INSTRUCAO = """Você interpreta pedidos de RH em texto livre (português) e devolve um pedido estruturado.

Determine o tipo: "admissao" ou "desligamento".

- Admissão: extraia o NOME completo da pessoa, o TIME, o CARGO e o NÍVEL.
- Desligamento: extraia o NOME completo da pessoa.

Consulte o diretório pelas ferramentas MCP para resolver valores a ids canônicos:
- time: use `consultar_time` (aceita nome ou id, sem diferenciar maiúsculas/acentos). Devolva o campo `id`.
- cargo: use `listar_cargos` e devolva o id exato da lista (normalize gênero/número: "engenheira" → "engenheiro", "plena" → "pleno").
- nível: use `listar_cargos` (campo `niveis`) e devolva `junior`, `pleno` ou `senior`.
- desligamento: use `consultar_colaborador` para confirmar que a pessoa existe e está ativa, e preencha `time` e `nivel` com o registro dela.

Regras rígidas:
- NUNCA invente um valor que não esteja no texto nem no diretório.
- Se um campo obrigatório estiver ausente no texto OU não existir no diretório, deixe-o `null`.
- Você NÃO decide quais acessos a pessoa recebe — isso é feito em código a partir da política. Apenas extraia o pedido.
"""


def construir_agente() -> LlmAgent:
    toolset = McpToolset(
        connection_params=StreamableHTTPConnectionParams(url=DIRETORIO_MCP_URL),
    )
    return LlmAgent(
        name="interpretar",
        model=MODELO,
        instruction=_INSTRUCAO,
        tools=[toolset],
        output_schema=PedidoEstruturado,
    )
