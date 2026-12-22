"""Cliente httpx dos quatro sistemas simulados, com idempotência (Garantia 3).

Cada sistema lida com chamada repetida de um jeito; a estratégia de cada um está
codificada aqui para que nenhuma escrita tenha efeito `duplicado` no registro:

- e-mail: 409 no duplicado → retry seguro;
- github: PUT idempotente (``ja_era_membro``);
- chat: header ``Idempotency-Key`` estável por (canal, e-mail);
- nuvem: sem chave de idempotência → GET-before-POST (e re-GET após ``grava_e_falha``).

As falhas vêm como status HTTP (503 = indisponível/sem efeito, 504 = gravou-e-
falhou/efeito aplicado), não como exceção — então a política de repetição é um
loop no cliente, não o ``RetryConfig`` do ADK.
"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

import httpx

from .config import NIMBUS_SISTEMAS_URL

MAX_TENTATIVAS = 20
INTERVALO_S = 0.05


def _client() -> httpx.Client:
    return httpx.Client(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0)


def _eh_retryavel(status: int) -> bool:
    return status in (503, 504)


async def _retry(fn: Callable[[], Awaitable[tuple[int, Any]]]) -> tuple[int, Any]:
    """Chama `fn` repetindo em 503/504 e erros de conexão, até sucesso ou limite."""
    ultimo: tuple[int, Any] = (0, None)
    for _ in range(MAX_TENTATIVAS):
        try:
            status, corpo = await fn()
        except httpx.HTTPError:
            time.sleep(INTERVALO_S)
            continue
        if _eh_retryavel(status):
            time.sleep(INTERVALO_S)
            continue
        return status, corpo
    return ultimo


# --- Criação (admissão) ---


async def criar_conta_email(email: str) -> dict[str, Any]:
    async def op():
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            r = await c.post("/email/contas", json={"email": email})
            return r.status_code, (r.json() if r.content else None)

    status, corpo = await _retry(op)
    efeito = "criado" if status == 201 else "ja_existia"
    return {"sistema": "email", "operacao": "criar_conta", "alvo": email, "status": status, "efeito": efeito}


async def adicionar_membro_github(time: str, email: str) -> dict[str, Any]:
    async def op():
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            r = await c.put(f"/github/times/{time}/membros/{email}")
            return r.status_code, (r.json() if r.content else None)

    status, corpo = await _retry(op)
    ja_era = bool(corpo and corpo.get("ja_era_membro"))
    efeito = "ja_existia" if ja_era else "criado"
    return {"sistema": "github", "operacao": "adicionar_membro", "alvo": f"{time}:{email}", "status": status, "efeito": efeito}


async def adicionar_membro_chat(canal: str, email: str) -> dict[str, Any]:
    chave = f"{canal}:{email}"

    async def op():
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            r = await c.post(
                f"/chat/canais/{canal}/membros",
                json={"email": email},
                headers={"Idempotency-Key": chave},
            )
            return r.status_code, (r.json() if r.content else None)

    status, corpo = await _retry(op)
    efeito = "ja_existia" if status == 200 else "criado"
    return {"sistema": "chat", "operacao": "adicionar_membro", "alvo": f"{canal}:{email}", "status": status, "efeito": efeito}


async def atribuir_papel_nuvem(email: str, papel: str) -> dict[str, Any]:
    """GET-before-POST: só cria se a atribuição ainda não existe (nuvem não tem idempotência)."""
    for _ in range(MAX_TENTATIVAS):
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            # 1. já existe?
            r = await c.get("/nuvem/papeis", params={"email": email})
            existentes = r.json().get("atribuicoes", []) if r.status_code == 200 else []
            if any(a.get("papel") == papel for a in existentes):
                return {"sistema": "nuvem", "operacao": "atribuir_papel", "alvo": f"{email}:{papel}", "status": 200, "efeito": "ja_existia"}
            # 2. cria
            r = await c.post("/nuvem/papeis", json={"email": email, "papel": papel})
            if r.status_code == 201:
                return {"sistema": "nuvem", "operacao": "atribuir_papel", "alvo": f"{email}:{papel}", "status": 201, "efeito": "criado"}
            # 503 (sem efeito) ou 504 (gravou-e-falhou) → repete (o GET no topo decide)
            if _eh_retryavel(r.status_code):
                time.sleep(INTERVALO_S)
                continue
            return {"sistema": "nuvem", "operacao": "atribuir_papel", "alvo": f"{email}:{papel}", "status": r.status_code, "efeito": "nenhum"}
    return {"sistema": "nuvem", "operacao": "atribuir_papel", "alvo": f"{email}:{papel}", "status": 0, "efeito": "nenhum"}


# --- Remoção (desligamento) ---


async def remover_conta_email(email: str) -> dict[str, Any]:
    async def op():
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            r = await c.delete(f"/email/contas/{email}")
            return r.status_code, None

    status, _ = await _retry(op)
    efeito = "removido" if status == 204 else "nao_encontrado"
    return {"sistema": "email", "operacao": "remover_conta", "alvo": email, "status": status, "efeito": efeito}


async def remover_membro_github(time: str, email: str) -> dict[str, Any]:
    async def op():
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            r = await c.delete(f"/github/times/{time}/membros/{email}")
            return r.status_code, None

    status, _ = await _retry(op)
    return {"sistema": "github", "operacao": "remover_membro", "alvo": f"{time}:{email}", "status": status, "efeito": "removido" if status == 204 else "nao_encontrado"}


async def remover_membro_chat(canal: str, email: str) -> dict[str, Any]:
    async def op():
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            r = await c.delete(f"/chat/canais/{canal}/membros/{email}")
            return r.status_code, None

    status, _ = await _retry(op)
    return {"sistema": "chat", "operacao": "remover_membro", "alvo": f"{canal}:{email}", "status": status, "efeito": "removido" if status == 204 else "nao_encontrado"}


async def remover_papeis_nuvem(email: str) -> list[dict[str, Any]]:
    """Remove todas as atribuições da pessoa na nuvem (GET → DELETE por id)."""
    resultados: list[dict[str, Any]] = []
    for _ in range(MAX_TENTATIVAS):
        async with httpx.AsyncClient(base_url=NIMBUS_SISTEMAS_URL, timeout=30.0) as c:
            r = await c.get("/nuvem/papeis", params={"email": email})
            atribuicoes = r.json().get("atribuicoes", []) if r.status_code == 200 else []
            if not atribuicoes:
                return [{"sistema": "nuvem", "operacao": "remover_atribuicao", "alvo": email, "status": 200, "efeito": "nao_encontrado"}]
            for a in atribuicoes:
                rd = await c.delete(f"/nuvem/papeis/{a['id']}")
                if _eh_retryavel(rd.status_code):
                    time.sleep(INTERVALO_S)
                    break  # reinicia o laço (refaz o GET)
                resultados.append({"sistema": "nuvem", "operacao": "remover_atribuicao", "alvo": a["id"], "status": rd.status_code, "efeito": "removido" if rd.status_code == 204 else "nenhum"})
            else:
                # removeu todos sem falha retryável
                return resultados
    return resultados
