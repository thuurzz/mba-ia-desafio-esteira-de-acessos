"""Workflow ADK da esteira de acessos (grafo com paralelismo, junção e HITL).

Grafo:

    START → interpretar (agente) → aplicar_politica (código, roteia por tipo)
        ├─ admissao → [4 provisionar em paralelo] → juntar → aprovar_sensiveis → provisionar_sensiveis → finalizar
        └─ desligamento → [4 revogar em paralelo] → juntar → finalizar

As cinco garantias vivem aqui (ver README para o apontamento exato de cada uma).
"""
from __future__ import annotations

from typing import Any

from google.adk.workflow import Workflow, Edge, START, JoinNode, node
from google.adk.events.request_input import RequestInput

from . import db, diretorio, politica, sistemas
from .agente import construir_agente


# --- interpretar: agente (lê o pedido, extrai os campos, null quando falta) ---
interpretar = construir_agente()


# --- validar: confere/resolve os campos pelo MCP e pergunta o que falta (código) ---

import unicodedata  # noqa: E402

_STOPWORDS = {"é", "do", "de", "da", "time", "o", "a", "os", "as", "no", "na", "em", "um", "uma", "para", "que", "qual", "e"}


def _normalizar(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto.strip().casefold())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


async def _resolver(campo: str, valor: Any) -> Any:
    """Resolve um valor bruto a um id canônico (ou registo) via MCP. None se não achar."""
    if campo == "time":
        t = await diretorio.consultar_time(str(valor))
        if t.get("encontrado"):
            return t["id"]
        for w in str(valor).split():
            if _normalizar(w) not in _STOPWORDS:
                t = await diretorio.consultar_time(w)
                if t.get("encontrado"):
                    return t["id"]
        return None
    if campo == "cargo":
        c = await diretorio.listar_cargos()
        for cg in c.get("cargos", []):
            if _normalizar(str(valor)) in (_normalizar(cg["id"]), _normalizar(cg["nome"])):
                return cg["id"]
        return None
    if campo == "nivel":
        c = await diretorio.listar_cargos()
        for n in c.get("niveis", []):
            if _normalizar(str(valor)) == _normalizar(n):
                return n
        return None
    if campo == "pessoa":
        col = await diretorio.consultar_colaborador(str(valor))
        if col.get("encontrado") and col.get("situacao") == "ativo":
            return col
        return None
    return valor


def _pergunta(campo: str, valor: Any, pedido: dict) -> str:
    pessoa = pedido.get("pessoa") or "a pessoa"
    if campo == "time":
        return f"O time '{valor}' não existe no diretório. Qual é o time de {pessoa}?" if valor else f"Qual é o time de {pessoa}?"
    if campo == "cargo":
        return f"O cargo '{valor}' não existe. Qual é o cargo de {pessoa}?" if valor else f"Qual é o cargo de {pessoa}?"
    if campo == "nivel":
        return f"O nível '{valor}' não existe. Qual é o nível de {pessoa}?" if valor else f"Qual é o nível de {pessoa}?"
    if campo == "pessoa":
        return f"Não encontrei '{valor}' no diretório. Qual é a pessoa?" if valor else "Qual é a pessoa?"
    return "?"


@node(name="validar", rerun_on_resume=True)
async def validar(ctx, node_input) -> Any:
    pedido = ctx.state.get("pedido")
    if pedido is None:
        pedido = dict(node_input) if isinstance(node_input, dict) else {}
        ctx.state["pedido"] = pedido

    # aplica a resposta do resume
    resp = ctx.resume_inputs.get("dado") if ctx.resume_inputs else None
    if resp is not None:
        campo = ctx.state.get("campo_pendente")
        canonico = await _resolver(campo, resp) if campo else None
        if canonico is None:
            ctx.state["campo_pendente"] = campo
            yield RequestInput(interrupt_id="dado", message=_pergunta(campo, resp, pedido), payload={"campo": campo})
            return
        if campo == "pessoa" and isinstance(canonico, dict):
            pedido["pessoa"] = canonico["nome"]
            pedido["time"] = canonico.get("time")
            pedido["nivel"] = canonico.get("nivel")
        else:
            pedido[campo] = canonico
        ctx.state["pedido"] = pedido

    tipo = pedido.get("tipo")

    if tipo == "admissao":
        if not pedido.get("pessoa"):
            ctx.state["campo_pendente"] = "pessoa"
            yield RequestInput(interrupt_id="dado", message="Qual é a pessoa a admitir?", payload={"campo": "pessoa"})
            return
        campos = ["time", "cargo", "nivel"]
    else:  # desligamento
        if not pedido.get("pessoa") or not pedido.get("time") or not pedido.get("nivel"):
            col = await _resolver("pessoa", pedido.get("pessoa")) if pedido.get("pessoa") else None
            if col is None:
                ctx.state["campo_pendente"] = "pessoa"
                yield RequestInput(interrupt_id="dado", message="Qual é a pessoa a desligar?", payload={"campo": "pessoa"})
                return
            pedido["pessoa"] = col["nome"]
            pedido["time"] = col["time"]
            pedido["nivel"] = col["nivel"]
            pedido["cargo"] = col.get("cargo")
        campos = []

    for campo in campos:
        valor = pedido.get(campo)
        canonico = await _resolver(campo, valor) if valor else None
        if canonico is None:
            ctx.state["campo_pendente"] = campo
            yield RequestInput(interrupt_id="dado", message=_pergunta(campo, valor, pedido), payload={"campo": campo})
            return
        pedido[campo] = canonico

    ctx.state["pedido"] = pedido
    yield pedido


# --- aplicar_politica: quem decide acesso é a política (Garantia 1), em código ---
@node(name="aplicar_politica")
async def aplicar_politica(ctx, node_input) -> Any:
    pedido = dict(node_input)
    ctx.state["pedido"] = pedido
    email = politica.derivar_email(pedido["pessoa"])

    pol = politica.carregar_politica()
    acessos = politica.calcular_acessos(pol, pedido.get("time"), pedido.get("nivel"))
    nao_sens, sens = politica.separar_sensiveis(acessos, pol)

    ctx.state["email"] = email
    ctx.state["acessos"] = acessos
    ctx.state["nao_sensiveis"] = nao_sens
    ctx.state["sensiveis"] = sens

    pedido_id = ctx.state.get("pedido_id")
    if pedido_id:
        db.apendar_trilha(pedido_id, "pedido_estruturado", pedido)

    if pedido["tipo"] == "admissao":
        t = await diretorio.consultar_time(pedido["time"])
        ctx.state["gestor"] = t.get("gestor") if t.get("encontrado") else None

    ctx.route = pedido["tipo"]  # "admissao" ou "desligamento"
    yield pedido


async def _trilha(ctx, etapa: str, detalhe: Any) -> None:
    pedido_id = ctx.state.get("pedido_id")
    if pedido_id:
        db.apendar_trilha(pedido_id, etapa, detalhe)


# --- provisionar (admissão): cria os acessos NÃO sensíveis, em paralelo ---


@node(name="provisionar_email")
async def provisionar_email(ctx, node_input) -> Any:
    if ctx.state["nao_sensiveis"].get("email"):
        r = await sistemas.criar_conta_email(ctx.state["email"])
        await _trilha(ctx, "chamada_sistema", r)
    yield {"email": bool(ctx.state["nao_sensiveis"].get("email"))}


@node(name="provisionar_github")
async def provisionar_github(ctx, node_input) -> Any:
    for t in ctx.state["nao_sensiveis"].get("times_github", []):
        r = await sistemas.adicionar_membro_github(t, ctx.state["email"])
        await _trilha(ctx, "chamada_sistema", r)
    yield {"github": ctx.state["nao_sensiveis"].get("times_github", [])}


@node(name="provisionar_chat")
async def provisionar_chat(ctx, node_input) -> Any:
    for c in ctx.state["nao_sensiveis"].get("canais", []):
        r = await sistemas.adicionar_membro_chat(c, ctx.state["email"])
        await _trilha(ctx, "chamada_sistema", r)
    yield {"chat": ctx.state["nao_sensiveis"].get("canais", [])}


@node(name="provisionar_nuvem")
async def provisionar_nuvem(ctx, node_input) -> Any:
    for p in ctx.state["nao_sensiveis"].get("papeis_nuvem", []):
        r = await sistemas.atribuir_papel_nuvem(ctx.state["email"], p)
        await _trilha(ctx, "chamada_sistema", r)
    yield {"nuvem": ctx.state["nao_sensiveis"].get("papeis_nuvem", [])}


# --- aprovar_sensiveis: nada sensível sem o gestor (Garantia 2) ---


@node(name="aprovar_sensiveis", rerun_on_resume=True)
async def aprovar_sensiveis(ctx, node_input) -> Any:
    tipo = ctx.state["pedido"]["tipo"]
    sens = ctx.state["sensiveis"]
    tem_sensivel = bool(
        sens.get("times_github") or sens.get("canais") or sens.get("papeis_nuvem")
    )

    if tipo != "admissao" or not tem_sensivel:
        ctx.state["aprovacao"] = None
        yield {"aprovacao": "nao_aplica"}
        return

    resp = ctx.resume_inputs.get("aprovacao") if ctx.resume_inputs else None
    if resp is not None:
        aprovado = resp.get("aprovado") if isinstance(resp, dict) else bool(resp)
        ctx.state["aprovacao"] = aprovado
        await _trilha(ctx, "decisao_gestor", {"aprovado": aprovado, "gestor": ctx.state.get("gestor")})
        yield {"aprovacao": aprovado}
        return

    if ctx.state.get("aprovacao") is not None:
        yield {"aprovacao": ctx.state["aprovacao"]}
        return

    yield RequestInput(
        interrupt_id="aprovacao",
        message="Há acessos sensíveis a aprovar. O gestor aprova?",
        payload={"gestor": ctx.state.get("gestor"), "sensiveis": sens},
    )


@node(name="provisionar_sensiveis")
async def provisionar_sensiveis(ctx, node_input) -> Any:
    if ctx.state["pedido"]["tipo"] == "admissao" and ctx.state.get("aprovacao") is True:
        sens = ctx.state["sensiveis"]
        email = ctx.state["email"]
        for t in sens.get("times_github", []):
            r = await sistemas.adicionar_membro_github(t, email)
            await _trilha(ctx, "chamada_sistema", r)
        for p in sens.get("papeis_nuvem", []):
            r = await sistemas.atribuir_papel_nuvem(email, p)
            await _trilha(ctx, "chamada_sistema", r)
        for c in sens.get("canais", []):
            r = await sistemas.adicionar_membro_chat(c, email)
            await _trilha(ctx, "chamada_sistema", r)
    yield {"sensiveis": ctx.state.get("aprovacao") is True}


# --- revogar (desligamento): remove TUDO, em paralelo (Garantia 5) ---


@node(name="revogar_email")
async def revogar_email(ctx, node_input) -> Any:
    r = await sistemas.remover_conta_email(ctx.state["email"])
    await _trilha(ctx, "chamada_sistema", r)
    yield {"email": r}


@node(name="revogar_github")
async def revogar_github(ctx, node_input) -> Any:
    for t in ctx.state["acessos"].get("times_github", []):
        r = await sistemas.remover_membro_github(t, ctx.state["email"])
        await _trilha(ctx, "chamada_sistema", r)
    yield {"github": ctx.state["acessos"].get("times_github", [])}


@node(name="revogar_chat")
async def revogar_chat(ctx, node_input) -> Any:
    for c in ctx.state["acessos"].get("canais", []):
        r = await sistemas.remover_membro_chat(c, ctx.state["email"])
        await _trilha(ctx, "chamada_sistema", r)
    yield {"chat": ctx.state["acessos"].get("canais", [])}


@node(name="revogar_nuvem")
async def revogar_nuvem(ctx, node_input) -> Any:
    resultados = await sistemas.remover_papeis_nuvem(ctx.state["email"])
    for r in resultados:
        await _trilha(ctx, "chamada_sistema", r)
    yield {"nuvem": ctx.state["acessos"].get("papeis_nuvem", [])}


# --- finalizar: nó terminal (um só), fecha o pedido ---


def _listar_acessos(acessos: dict, sensiveis: dict, incluir_sensivel: bool, email: str) -> list[str]:
    itens: list[str] = []
    if acessos.get("email"):
        itens.append(f"email:{email}")
    for t in acessos.get("times_github", []):
        if not incluir_sensivel and t in sensiveis.get("times_github", []):
            continue
        itens.append(f"github:{t}")
    for c in acessos.get("canais", []):
        if not incluir_sensivel and c in sensiveis.get("canais", []):
            continue
        itens.append(f"chat:{c}")
    for p in acessos.get("papeis_nuvem", []):
        if not incluir_sensivel and p in sensiveis.get("papeis_nuvem", []):
            continue
        itens.append(f"nuvem:{p}")
    return itens


@node(name="finalizar")
async def finalizar(ctx, node_input) -> Any:
    pedido = ctx.state["pedido"]
    acessos = ctx.state.get("acessos", {})
    sens = ctx.state.get("sensiveis", {})
    aprovado = ctx.state.get("aprovacao")
    email = ctx.state.get("email")

    if pedido["tipo"] == "admissao":
        criados = _listar_acessos(acessos, sens, incluir_sensivel=(aprovado is True), email=email)
        revogados: list[str] = []
    else:
        criados = []
        revogados = _listar_acessos(acessos, {}, incluir_sensivel=True, email=email)

    resultado = {"criados": criados, "revogados": revogados}
    ctx.state["resultado"] = resultado
    await _trilha(ctx, "concluido", resultado)
    yield {"pedido": pedido, "acessos": resultado}


# --- montagem do grafo ---


def construir_workflow() -> Workflow:
    juntar_prov = JoinNode(name="juntar_prov")
    juntar_rev = JoinNode(name="juntar_rev")
    return Workflow(
        name="esteira",
        edges=[
            Edge(from_node=START, to_node=interpretar),
            Edge(from_node=interpretar, to_node=validar),
            Edge(from_node=validar, to_node=aplicar_politica),
            # admissão: 4 provisionar em paralelo
            Edge(from_node=aplicar_politica, to_node=provisionar_email, route="admissao"),
            Edge(from_node=aplicar_politica, to_node=provisionar_github, route="admissao"),
            Edge(from_node=aplicar_politica, to_node=provisionar_chat, route="admissao"),
            Edge(from_node=aplicar_politica, to_node=provisionar_nuvem, route="admissao"),
            # desligamento: 4 revogar em paralelo
            Edge(from_node=aplicar_politica, to_node=revogar_email, route="desligamento"),
            Edge(from_node=aplicar_politica, to_node=revogar_github, route="desligamento"),
            Edge(from_node=aplicar_politica, to_node=revogar_chat, route="desligamento"),
            Edge(from_node=aplicar_politica, to_node=revogar_nuvem, route="desligamento"),
            # junção dos ramos
            Edge(from_node=provisionar_email, to_node=juntar_prov),
            Edge(from_node=provisionar_github, to_node=juntar_prov),
            Edge(from_node=provisionar_chat, to_node=juntar_prov),
            Edge(from_node=provisionar_nuvem, to_node=juntar_prov),
            Edge(from_node=revogar_email, to_node=juntar_rev),
            Edge(from_node=revogar_github, to_node=juntar_rev),
            Edge(from_node=revogar_chat, to_node=juntar_rev),
            Edge(from_node=revogar_nuvem, to_node=juntar_rev),
            # aprovação + finalização (admissão)
            Edge(from_node=juntar_prov, to_node=aprovar_sensiveis),
            Edge(from_node=aprovar_sensiveis, to_node=provisionar_sensiveis),
            Edge(from_node=provisionar_sensiveis, to_node=finalizar),
            # finalização (desligamento)
            Edge(from_node=juntar_rev, to_node=finalizar),
        ],
    )
