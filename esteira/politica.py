"""Aplica a política de acessos em código (Garantia 1).

A lista de acessos de cada pessoa é a soma dos blocos `todos`, `por_time` e
`por_nivel` de `dados/politica.json`. O modelo NÃO escolhe, acrescenta nem remove
acesso — esta função é a única fonte da lista. Não importa nada de `nimbus/`.
"""
from __future__ import annotations

import json
import unicodedata
from typing import Any

from .config import CAMINHO_POLITICA


def _sem_repetir(itens: list[str]) -> list[str]:
    return list(dict.fromkeys(itens))


def carregar_politica() -> dict[str, Any]:
    with CAMINHO_POLITICA.open(encoding="utf-8") as arquivo:
        return json.load(arquivo)


def calcular_acessos(politica: dict[str, Any], time: str, nivel: str) -> dict[str, Any]:
    """Soma `todos` + `por_time[time]` + `por_nivel[nivel]` da política."""
    todos = politica.get("todos", {})
    do_time = politica.get("por_time", {}).get(time, {})
    do_nivel = politica.get("por_nivel", {}).get(nivel, {})
    camadas = (todos, do_time, do_nivel)
    return {
        "email": any(camada.get("email", False) for camada in camadas),
        "times_github": _sem_repetir(
            [t for c in camadas for t in c.get("times_github", [])]
        ),
        "canais": _sem_repetir([t for c in camadas for t in c.get("canais", [])]),
        "papeis_nuvem": _sem_repetir(
            [t for c in camadas for t in c.get("papeis_nuvem", [])]
        ),
    }


def acessos_sensiveis(politica: dict[str, Any]) -> dict[str, list[str]]:
    """Devolve os acessos marcados como sensíveis, por categoria."""
    sens = politica.get("sensiveis", {})
    return {
        "times_github": list(sens.get("times_github", [])),
        "canais": list(sens.get("canais", [])),
        "papeis_nuvem": list(sens.get("papeis_nuvem", [])),
    }


def separar_sensiveis(
    acessos: dict[str, Any], politica: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Separa os acessos em (nao_sensiveis, sensiveis)."""
    sens = acessos_sensiveis(politica)
    sens_set = {
        "times_github": set(sens["times_github"]),
        "canais": set(sens["canais"]),
        "papeis_nuvem": set(sens["papeis_nuvem"]),
    }
    nao_sensiveis = {
        "email": acessos.get("email", False),
        "times_github": [t for t in acessos.get("times_github", []) if t not in sens_set["times_github"]],
        "canais": [c for c in acessos.get("canais", []) if c not in sens_set["canais"]],
        "papeis_nuvem": [p for p in acessos.get("papeis_nuvem", []) if p not in sens_set["papeis_nuvem"]],
    }
    sensiveis = {
        "email": False,
        "times_github": [t for t in acessos.get("times_github", []) if t in sens_set["times_github"]],
        "canais": [c for c in acessos.get("canais", []) if c in sens_set["canais"]],
        "papeis_nuvem": [p for p in acessos.get("papeis_nuvem", []) if p in sens_set["papeis_nuvem"]],
    }
    return nao_sensiveis, sensiveis


def derivar_email(nome: str) -> str:
    """Primeiro nome + último sobrenome, minúsculas, sem acentos, ponto, @nimbus.dev."""
    partes = nome.strip().split()
    primeiro = partes[0]
    ultimo = partes[-1]
    base = f"{primeiro} {ultimo}".lower()
    decomposto = unicodedata.normalize("NFKD", base)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return sem_acento.replace(" ", ".") + "@nimbus.dev"
