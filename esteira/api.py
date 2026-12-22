"""API FastAPI da esteira (contrato exato do enunciado).

Traduz pedido ↔ sessão ADK e pendência ↔ interrupt_id. O workflow roda via
`Runner.run_async`; a cada execução a API detecta se o pedido pausou (pendência)
ou concluiu (saída do nó `finalizar`).
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from google.adk import Runner
from google.genai import types
from google.adk.workflow.utils._workflow_hitl_utils import (
    create_request_input_response,
    get_request_input_interrupt_ids,
    has_request_input_function_call,
)
from google.adk.sessions.sqlite_session_service import SqliteSessionService

from . import db
from .config import SESSOES_DB_PATH
from .workflow import construir_workflow

app = FastAPI(title="Esteira de acessos da Nimbus")

APP_NAME = "esteira"
USER_ID = "rh"

_session_service = SqliteSessionService(db_path=SESSOES_DB_PATH)
_runner = Runner(
    node=construir_workflow(),
    app_name=APP_NAME,
    session_service=_session_service,
    auto_create_session=True,
)


class CorpoPedido(BaseModel):
    texto: str


class CorpoResposta(BaseModel):
    pendencia_id: str
    resposta: dict[str, Any] = Field(description="{\"texto\": ...} ou {\"aprovado\": true|false}")


# --- núcleo: rodar o workflow e interpretar o resultado ---


async def _executar(session_id: str, content: types.Content, state_delta: dict | None) -> tuple[list[dict], Any]:
    """Roda um turno do workflow. Devolve (pendencias detectadas, saida final)."""
    pendencias: list[dict] = []
    saida = None
    async for ev in _runner.run_async(
        user_id=USER_ID,
        session_id=session_id,
        new_message=content,
        state_delta=state_delta,
    ):
        if has_request_input_function_call(ev):
            for iid in get_request_input_interrupt_ids(ev):
                args = {}
                for part in ev.content.parts:
                    if part.function_call and part.function_call.id == iid:
                        args = part.function_call.args or {}
                if iid == "aprovacao":
                    payload = args.get("payload") or {}
                    pendencias.append({
                        "interrupt_id": iid,
                        "tipo": "aprovacao",
                        "mensagem": args.get("message", ""),
                        "gestor": payload.get("gestor"),
                        "sensiveis": payload.get("sensiveis"),
                    })
                else:
                    pendencias.append({
                        "interrupt_id": iid,
                        "tipo": "dado_faltante",
                        "mensagem": args.get("message", ""),
                        "gestor": None,
                        "sensiveis": None,
                    })
        if ev.output is not None:
            saida = ev.output
    return pendencias, saida


def _montar_resposta(pedido_id: str) -> dict[str, Any]:
    pedido = db.get_pedido(pedido_id)
    if pedido is None:
        return {}
    pend = db.pendencia_aberta(pedido_id)
    pendencia = None
    if pend:
        pendencia = {"id": pend["id"], "tipo": pend["tipo"], "mensagem": pend["mensagem"]}
        if pend["tipo"] == "aprovacao":
            pendencia["gestor"] = json.loads(pend["gestor"]) if pend["gestor"] else None
            pendencia["sensiveis"] = json.loads(pend["sensiveis_json"]) if pend["sensiveis_json"] else None
    acessos = pedido["acessos"] or {"criados": [], "revogados": []}
    return {
        "pedido_id": pedido["id"],
        "situacao": pedido["situacao"],
        "pendencia": pendencia,
        "pedido": pedido["pedido"],
        "acessos": acessos,
    }


def _gravar_pendencias(pedido_id: str, pendencias: list[dict]) -> None:
    for p in pendencias:
        pendencia_id = str(uuid.uuid4())
        db.criar_pendencia(
            pendencia_id=pendencia_id,
            pedido_id=pedido_id,
            interrupt_id=p["interrupt_id"],
            tipo=p["tipo"],
            mensagem=p["mensagem"],
            gestor=json.dumps(p["gestor"], ensure_ascii=False) if p["gestor"] else None,
            sensiveis=p["sensiveis"],
        )


# --- rotas ---


@app.post("/pedidos", status_code=201)
async def abrir_pedido(corpo: CorpoPedido) -> dict[str, Any]:
    pedido_id = str(uuid.uuid4())
    db.criar_pedido(pedido_id, corpo.texto, session_id=pedido_id)

    content = types.Content(role="user", parts=[types.Part(text=corpo.texto)])
    try:
        pendencias, saida = await _executar(
            pedido_id, content, state_delta={"pedido_id": pedido_id}
        )
    except Exception as e:  # noqa: BLE001
        db.atualizar_pedido(pedido_id, situacao="falhou")
        db.apendar_trilha(pedido_id, "falhou", {"erro": str(e)})
        return {
            "pedido_id": pedido_id,
            "situacao": "falhou",
            "pendencia": None,
            "pedido": None,
            "acessos": {"criados": [], "revogados": []},
        }

    if pendencias:
        _gravar_pendencias(pedido_id, pendencias)
        db.atualizar_pedido(pedido_id, situacao="aguardando_resposta")
    else:
        _finalizar_pedido(pedido_id, saida)

    return _montar_resposta(pedido_id)


def _finalizar_pedido(pedido_id: str, saida: Any) -> None:
    if isinstance(saida, dict):
        pedido = saida.get("pedido")
        acessos = saida.get("acessos")
    else:
        pedido = None
        acessos = None
    db.atualizar_pedido(pedido_id, situacao="concluido", pedido=pedido, acessos=acessos)


@app.post("/pedidos/{pedido_id}/respostas")
async def responder_pendencia(pedido_id: str, corpo: CorpoResposta) -> dict[str, Any]:
    pedido = db.get_pedido(pedido_id)
    if pedido is None:
        raise HTTPException(status_code=404, detail="pedido não encontrado")

    pend = db.get_pendencia(corpo.pendencia_id, pedido_id)
    if pend is None or pend["respondida"]:
        raise HTTPException(status_code=409, detail="pendência inexistente ou já respondida")

    if pend["tipo"] == "aprovacao":
        resposta = {"aprovado": bool(corpo.resposta.get("aprovado"))}
    else:
        resposta = {"result": corpo.resposta.get("texto", "")}

    db.marcar_pendencia_respondida(pend["id"])
    db.apendar_trilha(pedido_id, "resposta_rh", {"pendencia": corpo.pendencia_id, "resposta": corpo.resposta})

    part = create_request_input_response(pend["interrupt_id"], resposta)
    content = types.Content(role="user", parts=[part])

    try:
        pendencias, saida = await _executar(pedido["session_id"], content, state_delta=None)
    except Exception as e:  # noqa: BLE001
        db.atualizar_pedido(pedido_id, situacao="falhou")
        db.apendar_trilha(pedido_id, "falhou", {"erro": str(e)})
        return _montar_resposta(pedido_id)

    if pendencias:
        _gravar_pendencias(pedido_id, pendencias)
        db.atualizar_pedido(pedido_id, situacao="aguardando_resposta")
    else:
        _finalizar_pedido(pedido_id, saida)

    return _montar_resposta(pedido_id)


@app.get("/pedidos/{pedido_id}")
async def consultar_pedido(pedido_id: str) -> dict[str, Any]:
    resp = _montar_resposta(pedido_id)
    if not resp:
        raise HTTPException(status_code=404, detail="pedido não encontrado")
    return resp


@app.get("/pedidos/{pedido_id}/trilha")
async def consultar_trilha(pedido_id: str) -> list[dict[str, Any]]:
    if db.get_pedido(pedido_id) is None:
        raise HTTPException(status_code=404, detail="pedido não encontrado")
    return db.get_trilha(pedido_id)
