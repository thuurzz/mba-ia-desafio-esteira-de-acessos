"""Persistência dos pedidos, pendências e trilha (SQLite via stdlib)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DB_PATH


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _conectar() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with _conectar() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pedidos (
                id TEXT PRIMARY KEY,
                texto TEXT NOT NULL,
                situacao TEXT NOT NULL,
                pedido_json TEXT,
                acessos_json TEXT,
                session_id TEXT,
                criado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pendencias (
                id TEXT PRIMARY KEY,
                pedido_id TEXT NOT NULL,
                interrupt_id TEXT NOT NULL,
                tipo TEXT NOT NULL,
                mensagem TEXT,
                gestor TEXT,
                sensiveis_json TEXT,
                respondida INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS trilha (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pedido_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                etapa TEXT NOT NULL,
                detalhe TEXT
            );
            """
        )


# --- pedidos ---


def criar_pedido(pedido_id: str, texto: str, session_id: str) -> None:
    with _conectar() as conn:
        conn.execute(
            "INSERT INTO pedidos (id, texto, situacao, session_id, criado_em) "
            "VALUES (?, ?, 'aguardando_resposta', ?, ?)",
            (pedido_id, texto, session_id, _agora()),
        )


def get_pedido(pedido_id: str) -> dict[str, Any] | None:
    with _conectar() as conn:
        row = conn.execute(
            "SELECT * FROM pedidos WHERE id = ?", (pedido_id,)
        ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "texto": row["texto"],
        "situacao": row["situacao"],
        "pedido": json.loads(row["pedido_json"]) if row["pedido_json"] else None,
        "acessos": json.loads(row["acessos_json"]) if row["acessos_json"] else None,
        "session_id": row["session_id"],
        "criado_em": row["criado_em"],
    }


def atualizar_pedido(
    pedido_id: str,
    *,
    situacao: str | None = None,
    pedido: dict[str, Any] | None = None,
    acessos: dict[str, Any] | None = None,
) -> None:
    campos: list[str] = []
    valores: list[Any] = []
    if situacao is not None:
        campos.append("situacao = ?")
        valores.append(situacao)
    if pedido is not None:
        campos.append("pedido_json = ?")
        valores.append(json.dumps(pedido, ensure_ascii=False))
    if acessos is not None:
        campos.append("acessos_json = ?")
        valores.append(json.dumps(acessos, ensure_ascii=False))
    if not campos:
        return
    valores.append(pedido_id)
    with _conectar() as conn:
        conn.execute(
            f"UPDATE pedidos SET {', '.join(campos)} WHERE id = ?", valores
        )


# --- pendências ---


def criar_pendencia(
    pendencia_id: str,
    pedido_id: str,
    interrupt_id: str,
    tipo: str,
    mensagem: str,
    gestor: str | None = None,
    sensiveis: dict[str, Any] | None = None,
) -> None:
    with _conectar() as conn:
        conn.execute(
            "INSERT INTO pendencias (id, pedido_id, interrupt_id, tipo, mensagem, "
            "gestor, sensiveis_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                pendencia_id,
                pedido_id,
                interrupt_id,
                tipo,
                mensagem,
                gestor,
                json.dumps(sensiveis, ensure_ascii=False) if sensiveis else None,
            ),
        )


def get_pendencia_por_interrupt(interrupt_id: str) -> dict[str, Any] | None:
    with _conectar() as conn:
        row = conn.execute(
            "SELECT * FROM pendencias WHERE interrupt_id = ?", (interrupt_id,)
        ).fetchone()
    if row is None:
        return None
    return dict(row)


def get_pendencia(pendencia_id: str, pedido_id: str) -> dict[str, Any] | None:
    with _conectar() as conn:
        row = conn.execute(
            "SELECT * FROM pendencias WHERE id = ? AND pedido_id = ?",
            (pendencia_id, pedido_id),
        ).fetchone()
    return dict(row) if row else None


def marcar_pendencia_respondida(pendencia_id: str) -> None:
    with _conectar() as conn:
        conn.execute(
            "UPDATE pendencias SET respondida = 1 WHERE id = ?", (pendencia_id,)
        )


def pendencia_aberta(pedido_id: str) -> dict[str, Any] | None:
    """Devolve a pendência não respondida do pedido, se houver."""
    with _conectar() as conn:
        row = conn.execute(
            "SELECT * FROM pendencias WHERE pedido_id = ? AND respondida = 0 "
            "ORDER BY id LIMIT 1",
            (pedido_id,),
        ).fetchone()
    return dict(row) if row else None


# --- trilha ---


def apendar_trilha(pedido_id: str, etapa: str, detalhe: Any = None) -> None:
    with _conectar() as conn:
        conn.execute(
            "INSERT INTO trilha (pedido_id, ts, etapa, detalhe) VALUES (?, ?, ?, ?)",
            (
                pedido_id,
                _agora(),
                etapa,
                json.dumps(detalhe, ensure_ascii=False, default=str)
                if detalhe is not None
                else None,
            ),
        )


def get_trilha(pedido_id: str) -> list[dict[str, Any]]:
    with _conectar() as conn:
        rows = conn.execute(
            "SELECT ts, etapa, detalhe FROM trilha WHERE pedido_id = ? ORDER BY id",
            (pedido_id,),
        ).fetchall()
    return [
        {
            "horario": r["ts"],
            "etapa": r["etapa"],
            "detalhe": json.loads(r["detalhe"]) if r["detalhe"] else None,
        }
        for r in rows
    ]
