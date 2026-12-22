# Acesso na medida: a esteira de acessos da Nimbus

Uma API que transforma um pedido de RH em texto livre (admissão/desligamento) nos
acessos exatos previstos pela política, criados uma única vez, com aprovação
humana para o que é sensível. Construída com **Google ADK** (workflow + agente) e
**Gemini** (Google AI Studio).

Em uma frase: **o modelo lê o pedido, a política decide o acesso e o código
garante que ele aconteça uma única vez.**

## Arquitetura

```
FastAPI (contrato da API) → ADK Runner (Workflow) → SQLite (pedidos/pendências/trilha)
                                                    + sistemas simulados (httpx)
                                                    + diretório (MCP)
```

O grafo do workflow (`esteira/workflow.py`):

```mermaid
flowchart TD
    START[START] --> INT[interpretar<br/>LlmAgent single_turn + MCP]
    INT --> VAL[validar<br/>FunctionNode rerun_on_resume]
    VAL --> POL[aplicar_politica<br/>FunctionNode, roteia por tipo]
    POL -->|admissao| E[provisionar_email]
    POL -->|admissao| G[provisionar_github]
    POL -->|admissao| C[provisionar_chat]
    POL -->|admissao| N[provisionar_nuvem]
    POL -->|desligamento| RE[revogar_email]
    POL -->|desligamento| RG[revogar_github]
    POL -->|desligamento| RC[revogar_chat]
    POL -->|desligamento| RN[revogar_nuvem]
    E --> JP[JoinNode juntar_prov]
    G --> JP
    C --> JP
    N --> JP
    RE --> JR[JoinNode juntar_rev]
    RG --> JR
    RC --> JR
    RN --> JR
    JP --> AP[aprovar_sensiveis<br/>RequestInput]
    AP --> PS[provisionar_sensiveis]
    PS --> FIM[finalizar]
    JR --> FIM
```

### Cada nó e por quê

- **`interpretar`** (`esteira/agente.py`) — um `LlmAgent` em modo `single_turn`,
  com `output_schema=PedidoEstruturado` e um `MCPToolset` apontando para o
  diretório. O modelo **só extrai** o pedido (`tipo`, `pessoa`, `time`, `cargo`,
  `nivel`) e resolve os valores a ids canônicos via MCP; campo ausente/inexistente
  vira `null`. Ele não decide acesso.
- **`validar`** (`esteira/workflow.py`) — nó de código (`FunctionNode`,
  `rerun_on_resume=True`). Confere os campos **pelo MCP** (`esteira/diretorio.py`).
  Se falta um campo ou o valor não existe no diretório, faz `yield RequestInput`
  (`tipo=dado_faltante`) e pausa; na resposta, resolve o valor e revalida até
  completar. Nada é criado antes da resposta.
- **`aplicar_politica`** — nó de código. Calcula a lista de acessos **em código**
  a partir de `dados/politica.json` (`esteira/politica.py`), deriva o e-mail e
  separa o que é sensível. Emite `ctx.route` (`admissao`/`desligamento`) para
  rotear no grafo.
- **`provisionar_*`** (admissão) e **`revogar_*`** (desligamento) — quatro nós por
  caminho, um por sistema, disparados **em paralelo** (fan-out no grafo). Cada um
  usa o cliente idempotente de `esteira/sistemas.py` e registra a chamada na trilha.
- **`aprovar_sensiveis`** (`rerun_on_resume=True`) — se há acessos sensíveis, faz
  `yield RequestInput` (`tipo=aprovacao`, com o gestor e os sensíveis) e pausa; os
  não-sensíveis já foram criados enquanto o gestor decide.
- **`provisionar_sensiveis`** — cria os sensíveis após a aprovação (idempotente).
- **`finalizar`** — nó terminal único; grava o resumo `criados`/`revogados`.

### Persistência (duas bases SQLite)

- `var/esteira.db` (stdlib `sqlite3`, `esteira/db.py`) — pedidos, pendências e
  trilha.
- `var/sessoes.db` (`SqliteSessionService` do ADK) — sessões e eventos do
  workflow. É isto que faz a pendência **sobreviver a reinício**: os eventos
  (inclusive o `RequestInput` pendente) ficam persistidos e o workflow reconstrói
  o estado dos nós no resume.

A API (`esteira/api.py`) traduz `pedido_id ↔ session_id` e
`pendencia_id ↔ interrupt_id`, e a cada `Runner.run_async` detecta se o pedido
pausou (pendência) ou concluiu (saída do nó `finalizar`).

## Garantias

Cada garantia aponta o arquivo/trecho que a implementa e por que não depende do
que o modelo decide.

### 1. Quem decide acesso é a política

`esteira/politica.py` → `calcular_acessos()` soma os blocos `todos` + `por_time` +
`por_nivel` de `dados/politica.json`, e `separar_sensiveis()` marca os sensíveis.
O nó `aplicar_politica` (`esteira/workflow.py`) é o único que monta a lista. O
agente nunca emite lista de acessos — só o `PedidoEstruturado`. A lista não
depende do modelo: é função pura de `(time, nivel)`.

### 2. Nada sensível sem o gestor

`aprovar_sensiveis` (`esteira/workflow.py`) faz `yield RequestInput` com
`payload={gestor, sensiveis}` e só segue para `provisionar_sensiveis` quando a
resposta chega pela API. A pendência vive no SQLite (`pendencias`) e a sessão no
`SqliteSessionService`; no reinício, `GET /pedidos/{id}` ainda mostra a pendência
porque o interrupt fica persistido nos eventos da sessão. Aprovação cria os
sensíveis; recusa conclui sem eles (e o verificador com `--sem-sensiveis` fecha).

### 3. Cada acesso acontece uma vez só

`esteira/sistemas.py` codifica a estratégia idempotente de cada sistema:
- **e-mail**: `POST /email/contas` — `409` no duplicado é tratado como "já existe";
- **github**: `PUT` idempotente (`ja_era_membro`);
- **chat**: header `Idempotency-Key` estável por `(canal, e-mail)`;
- **nuvem**: `GET /nuvem/papeis?email=...` antes do `POST` (e re-`GET` após
  `grava_e_falha`, que aplica o efeito antes de responder `504`).

A repetição é um loop no cliente (`_retry`), que re-tenta em `503`/`504`/erro de
conexão; os sistemas devolvem status HTTP (não exceção), então o `RetryConfig` do
ADK não cobre. Nenhuma chamada tem efeito `duplicado` no registro.

### 4. Os quatro sistemas em paralelo

O fan-out do grafo (`Edge`s de `aplicar_politica` para os quatro nós) é agendado
pelo `Workflow` como tasks `asyncio` concorrentes. No registro, as chamadas a
sistemas diferentes têm intervalos de tempo sobrepostos.

### 5. Desligamento não deixa sobra

`aplicar_politica` roteia `desligamento` para os quatro nós `revogar_*`, que
removem **todos** os acessos (inclusive sensíveis) iterando os times/canais da
política, sempre filtrando pelo e-mail da pessoa — ninguém mais é tocado. O loop
de repetição insiste até concluir mesmo com um sistema fora do ar.

### Trilha de auditoria

`esteira/db.py` → `apendar_trilha()`; os nós registram o pedido estruturado, cada
chamada aos sistemas (com o resultado), as respostas do RH e a decisão do gestor.
A trilha é gravada no código (não só por hook do ADK), porque a saída de um agente
não chega ao plugin como saída de nó. Persiste em `var/esteira.db` (sobrevive a
reinício).

## Como rodar

Pré-requisitos: Python 3.12+, `uv`.

1. Instale as dependências:

   ```bash
   uv sync
   ```

2. Configure a chave do Gemini. Copie `.env.example` para `.env` e preencha:

   ```bash
   cp .env.example .env
   # edite .env e defina GOOGLE_API_KEY=<sua chave do Google AI Studio>
   ```

   (`NIMBUS_SISTEMAS_URL` e `DIRETORIO_MCP_URL` já têm os valores padrão.)

3. Suba os dois serviços da Nimbus (em terminais separados, a partir da raiz do
   projeto):

   ```bash
   uv run nimbus-sistemas     # sistemas simulados em http://localhost:8100
   uv run nimbus-diretorio    # diretório da empresa em http://localhost:8765/mcp
   ```

4. Suba a API (em outro terminal):

   ```bash
   uv run esteira              # API em http://localhost:8000
   ```

### Contrato da API

- `POST /pedidos` `{"texto": "..."}` → `201` `{pedido_id, situacao, pendencia, pedido, acessos}`.
- `POST /pedidos/{id}/respostas` `{"pendencia_id": "...", "resposta": {"texto": "..." | "aprovado": true|false}}` → `200` (mesmo objeto) | `409`.
- `GET /pedidos/{id}` → `200` | `404`.
- `GET /pedidos/{id}/trilha` → `200` lista em ordem | `404`.

### Conferir o resultado

```bash
uv run nimbus-verificar --pessoa carla.mendes@nimbus.dev --time risco --cargo engenheiro-de-software --nivel pleno
uv run nimbus-verificar --pessoa marcos.vieira@nimbus.dev --desligado
```

Código de saída `0` = acessos conforme a política.
