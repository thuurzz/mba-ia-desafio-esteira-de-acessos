# Design — Esteira de acessos da Nimbus

## Visão geral

`FastAPI (contrato da API) → ADK Runner (Workflow) → SQLite (pedidos/pendências/trilha) + sistemas simulados (httpx) + diretório (MCP)`.

O texto livre do RH entra pela API, o **agente** extrai o pedido estruturado, a
**política** (em código) decide os acessos, o **workflow** provisiona os quatro
sistemas em paralelo com idempotência, e o **gestor** aprova o que é sensível.
Tudo auditado numa trilha persistente.

```mermaid
flowchart LR
    RH[RH / avaliador] -->|POST /pedidos| API[FastAPI :8000]
    API -->|run_async| RUN[ADK Runner]
    RUN --> WF[Workflow ADK]
    WF --> AG[Agente LlmAgent<br/>interpreta pedido]
    AG -->|MCP streamable-http| DIR[Diretório :8765/mcp]
    WF --> POL[Política em código<br/>dados/politica.json]
    WF -->|httpx idempotente| SIS[Sistemas :8100<br/>email/github/chat/nuvem]
    WF -->|RequestInput| API
    API --> SQL[(SQLite<br/>pedidos/pendências/trilha)]
    RUN --> SESS[(SqliteSessionService<br/>sessões/eventos)]
```

## Componentes (novo pacote `esteira/`)

| Módulo | Responsabilidade |
|---|---|
| `esteira/api.py` | FastAPI: `POST /pedidos`, `POST /pedidos/{id}/respostas`, `GET /pedidos/{id}`, `GET /pedidos/{id}/trilha`. Traduz pedido↔sessão ADK e pendência↔interrupt_id. |
| `esteira/agente.py` | `LlmAgent` (single_turn, `output_schema=PedidoEstruturado`) com `MCPToolset` apontando para `http://localhost:8765/mcp`. |
| `esteira/workflow.py` | `Workflow` ADK: grafo com agente → política → 4 ramos paralelos → junção → aprovação → finalização, e o ramo de desligamento. |
| `esteira/politica.py` | Aplica `dados/politica.json` em código (soma `todos`+`por_time`+`por_nivel`), marca sensíveis, deriva o e-mail. **Não importa nada de `nimbus/`.** |
| `esteira/sistemas.py` | Cliente httpx dos 4 sistemas com a estratégia de idempotência de cada um. |
| `esteira/diretorio.py` | Cliente MCP do diretório (usa a lib `mcp` para `listar_times`/`consultar_time`/`listar_cargos`/`consultar_colaborador`). |
| `esteira/db.py` | SQLite via stdlib `sqlite3`: tabelas `pedidos`, `pendencias`, `trilha`. |
| `esteira/trilha.py` | Registra cada etapa/chamada na trilha de auditoria. |
| `esteira/main.py` | Entrypoint `uv run esteira` (uvicorn na porta 8000). |

### Persistência (duas bases SQLite)

- **`var/esteira.db`** (stdlib `sqlite3`, decisão do Arthur): pedidos, pendências
  e trilha — os dados de negócio que a API expõe.
- **`var/sessoes.db`** (`SqliteSessionService` do ADK, `aiosqlite` — já é
  dependência do `google-adk`, zero dependência extra): sessões e eventos do
  workflow. É isto que faz a pendência **sobreviver a reinício**: os eventos
  (incluindo o `RequestInput` pendente e os outputs dos nós) ficam persistidos, e
  o `_scan_child_events` reconstrói o estado dos nós a partir deles no resume.

## O grafo do workflow (ADK `Workflow`)

```mermaid
flowchart TD
    START[START] --> INT[interpretar<br/>LlmAgent single_turn]
    INT --> VAL[validar<br/>FunctionNode rerun_on_resume]
    VAL -->|dado faltante/inválido| VAL
    VAL -->|route=tipo| ROTA{tipo}
    ROTA -->|admissao| POL[aplicar_politica<br/>FunctionNode]
    ROTA -->|desligamento| REV[revogar_tudo]
    POL --> FAN[fan-out: 4 ramos paralelos]
    FAN --> E[email<br/>criar_conta]
    FAN --> G[github<br/>adicionar_membro]
    FAN --> C[chat<br/>adicionar_membro]
    FAN --> N[nuvem<br/>atribuir_papel]
    E --> JOIN[JoinNode]
    G --> JOIN
    C --> JOIN
    N --> JOIN
    REV --> JREV[JoinNode]
    JOIN --> AP[aprovar_sensiveis<br/>FunctionNode]
    AP -->|sem sensível| FIM[finalizar]
    AP -->|tem sensível| PS[provisionar_sensiveis]
    PS --> FIM
    JREV --> FIM
```

### Nós e garantias

- **`interpretar`** — `LlmAgent(single_turn, output_schema=PedidoEstruturado)`
  com `MCPToolset`. O modelo lê o texto e devolve `{tipo, pessoa, time, cargo,
  nivel}` (campos ausentes ficam `null`). O modelo **não escolhe acesso** — só
  extrai o pedido. A validação definitiva contra o diretório é do nó seguinte.
- **`validar`** (FunctionNode, `rerun_on_resume=True`) — consulta o diretório
  **pelo MCP** (`esteira/diretorio.py`) para conferir time/cargo/nível (admissão)
  e a pessoa (desligamento). Se falta um campo, ou se o valor não existe no
  diretório, **yield `RequestInput`** (`tipo=dado_faltante`) e o ramo pausa. No
  resume, o nó relê `ctx.resume_inputs`, junta a resposta, revalida — repetindo
  até estar completo. **Nada é criado antes da resposta.**
- **`aplicar_politica`** (FunctionNode) — calcula a lista de acessos **em código**
  a partir de `dados/politica.json` (Garantia 1) e deriva o e-mail. Separa o que
  é sensível (`infraestrutura` no GitHub, `deploy-producao` na nuvem) para o nó de
  aprovação.
- **4 ramos paralelos** (`email`/`github`/`chat`/`nuvem` como `FunctionNode`) —
  fan-out a partir de `aplicar_politica`; o `Workflow` agenda nós prontos como
  tasks `asyncio` concorrentes (Garantia 4). Cada nó provê **só os acessos
  não-sensíveis**, com retry + idempotência (Garantia 3).
- **`JoinNode`** — espera os 4 ramos terminarem (`_requires_all_predecessors`).
- **`aprovar_sensiveis`** (FunctionNode) — se há acessos sensíveis, **yield
  `RequestInput`** (`tipo=aprovacao`, `payload` = gestor + acessos sensíveis);
  senão segue direto. Os não-sensíveis já foram criados em paralelo enquanto o
  gestor decide (Garantia 2).
- **`provisionar_sensiveis`** (FunctionNode) — roda após a aprovação; cria os
  sensíveis (idempotente). Se o gestor recusou, conclui sem eles.
- **`revogar_tudo` + `JoinNode`** — ramo de desligamento (roteamento no grafo):
  remove **todos** os acessos nos 4 sistemas, inclusive sensíveis, sem tocar em
  ninguém mais (Garantia 5).
- **`finalizar`** (nó terminal) — marca `concluido`, grava `acessos{criados,
  revogados}` no banco e fecha a trilha.

### Rotação/roteamento

O `Workflow` usa `Edge` com `route`/`DEFAULT_ROUTE` (`google.adk.workflow`).
`validar` emite `route='admissao'|'desligamento'` (via `ctx.actions.route`), e o
grafo roteia para `aplicar_politica` ou `revogar_tudo` (Garantia 5 — "roteamento
no grafo").

## As cinco garantias → onde vivem no código

1. **Política decide** — `esteira/politica.py` (`calcular_acessos`, soma dos 3
   blocos + marcação de sensíveis). O agente não emite lista de acessos.
2. **Nada sensível sem gestor** — `aprovar_sensiveis` yield `RequestInput` +
   `provisionar_sensiveis` após aprovação; persistência via `SqliteSessionService`.
3. **Uma vez só** — `esteira/sistemas.py`:
   - e-mail: `POST` e trata `409` como "já existe" (sem re-criar);
   - github: `PUT` idempotente (`ja_era_membro`);
   - chat: `Idempotency-Key` por (canal, e-mail) — retry devolve o registro anterior;
   - nuvem: `GET /nuvem/papeis?email=...` **antes** de `POST` (check-before-create),
     e re-`GET` após `grava_e_falha` (que aplica o efeito antes do 504).
   - Retry de escrita em loop no próprio código (os sistemas devolvem status HTTP
     de erro, não exceção) — `RetryConfig` do ADK retry é por-exceção e não cobre
     `503/504`; a política de repetição fica no cliente httpx.
4. **Paralelo** — fan-out no grafo + `asyncio` concorrente do `Workflow`.
5. **Sem sobra** — `revogar_tudo` remove tudo nos 4 sistemas (inclusive sensíveis),
   iterando os times/canais da política; nunca toca em outros e-mails.

## Decisões técnicas verificadas (ADK 2.2.0, inspecionado)

- **Workflow**: `google.adk.workflow.Workflow(edges=[...])`, `FunctionNode`,
  `JoinNode`, `@node(...)`, `Edge`, `DEFAULT_ROUTE`, `RetryConfig`.
- **Agente como nó**: `LlmAgent(name=..., model="gemini-2.5-flash", instruction=...,
  tools=[MCPToolset(...)], output_schema=PedidoEstruturado)` — em nó vira
  `single_turn` por padrão. Modelo Gemini via `google-genai` com chave em
  `GOOGLE_API_KEY` (AI Studio), lida do `.env`.
- **MCP**: `McpToolset(connection_params=StreamableHTTPConnectionParams(
  url="http://localhost:8765/mcp"))`; a lib `mcp` já é dependência do projeto.
- **HITL**: nó yield `RequestInput(interrupt_id=..., message=..., payload=...)`;
  vira evento `adk_request_input` com `long_running_tool_ids=[interrupt_id]`.
  Resume = enviar `FunctionResponse` (`create_request_input_response`) como
  `new_message` no `Runner.run_async`.
- **Sessão**: `SqliteSessionService(db_path="var/sessoes.db")`; `Runner(
  node=workflow, app_name=..., session_service=..., ...).run_async(user_id=...,
  session_id=..., new_message=...)`.
- **Trilha**: registrada pelo **nosso código** (a cada chamada httpx e a cada
  pergunta/resposta/decisão), não só por hook do ADK — o enunciado avisa que "a
  saída de um agente não chega ao plugin como saída de nó", então a trilha
  fidedigna é a que a nossa camada de provisionamento escreve diretamente.

## Mapeamento pedido ↔ sessão ADK

- `pedido_id` (API) → `session_id` (ADK), guardado na tabela `pedidos`.
- `pendencia_id` (API) → `interrupt_id` do `RequestInput`, guardado em `pendencias`.
- `POST /pedidos/{id}/respostas` constrói o `FunctionResponse` com o
  `interrupt_id` da pendência e chama `run_async` de novo com o `session_id`
  guardado — o workflow retoma exatamente no nó que pausou (reconstruído dos
  eventos persistidos). Responder de novo a mesma pendência → `409` (checa se a
  pendência já foi respondida no banco).

## Riscos / pontos a confirmar com spike

> **Spike executado (verificado na prática, ADK 2.2.0):**
> - **Resume funciona**: `ctx.resume_inputs` = `{interrupt_id: resposta_desempacotada}`;
>   nó com `rerun_on_resume=True` re-roda e lê `ctx.resume_inputs[interrupt_id]`.
>   A resposta `{"result": "dados"}` chega como `"dados"`.
> - **Paralelismo funciona**: fan-out agenda nós como tasks `asyncio` concorrentes
>   (3 ramos de 0.3s concluem em ~0.3s).
> - **Roteamento funciona**: nó seta `ctx.route = "..."`; `Edge(route=...)` casa.
> - **Restrição descoberta**: o `Workflow` exige **no máximo UM nó terminal com
>   saída** — todos os caminhos (admissão e desligamento) devem convergir para um
>   único `finalizar`. Um grafo com 2 terminais que produzem output lança
>   `ValueError: multiple terminal nodes`.
> - **`Workflow` exige `name`** (campo obrigatório do `BaseNode`).
> - **Sessão**: `Runner(node=..., auto_create_session=True)` cria a sessão na
>   primeira chamada; `SqliteSessionService.get_session()` devolve os eventos
>   persistidos (a base do resume pós-reinício).

- O **loop de `validar`** (perguntar → responder → revalidar até completo) — o
  spike validou UMA pergunta; o loop de múltiplas perguntas no mesmo nó com
  `rerun_on_resume=True` segue como ponto a exercitar no fluxo do avaliador
  (cenário "time inexistente → pergunta de novo").
- **Chave do modelo / cota**: usar um modelo para desenvolvimento e outro para a
  validação final, medindo latência — ver `README` do desafio ("dicas finais").
