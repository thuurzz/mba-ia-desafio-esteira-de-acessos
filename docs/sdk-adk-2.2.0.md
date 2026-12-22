# Notas de API do Google ADK 2.2.0 (VERIFICADO por inspeção + spike)

> **Confie nestas notas sobre tutoriais; não re-derive.** Estas assinaturas foram
> verificadas contra o pacote instalado `google-adk==2.2.0` (Python 3.12, via
> `uv sync`). O interpretador é `.venv/bin/python` — use sempre ele, não crie
> outra venv.

## Imports e assinaturas reais

```python
from google.adk import Runner
from google.adk.workflow import (
    Workflow, BaseNode, FunctionNode, JoinNode, node, START, Edge, DEFAULT_ROUTE, RetryConfig,
)
from google.adk.events.request_input import RequestInput
from google.adk.events.event import Event
from google.adk.workflow.utils._workflow_hitl_utils import (
    create_request_input_response,   # (interrupt_id, response: Mapping) -> types.Part
    has_request_input_function_call, # (event) -> bool
    get_request_input_interrupt_ids, # (event) -> list[str]
)
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.adk.agents.llm_agent import LlmAgent
from google.genai import types
```

## Workflow (grafo)

- `Workflow(name=..., edges=[...])` — `name` é **obrigatório**.
- **Um ÚNICO nó terminal pode produzir output**; 2+ terminais com output lançam
  `ValueError: multiple terminal nodes`. Todos os caminhos convergem num `finalizar`.
- Nós: `@node(name="...", rerun_on_resume=True|False)` em função sync/async.
  A função recebe `ctx: Context` e `node_input`, e **`yield`** o resultado (nunca
  `return` com valor em generator). Pode `yield RequestInput(...)`.
- `FunctionNode` em modo `state` (default) lê parâmetros extras de `ctx.state`;
  o parâmetro `node_input` recebe o output do nó anterior.
- `JoinNode(name="...")` — espera TODOS os predecessores; recebe um dict
  `{nome_do_predecessor: output}`.
- `Edge(from_node=..., to_node=..., route=...)`; `START` marca a entrada.
  Fan-out = várias arestas saindo do mesmo nó (rodam em paralelo).
- Roteamento: nó seta `ctx.route = "admissao"` (string); aresta `Edge(route="admissao")`
  só é seguida quando o route emitido casa. `DEFAULT_ROUTE` = fallback.

## HITL (RequestInput + resume)

- Nó pausa fazendo `yield RequestInput(interrupt_id="x", message="pergunta",
  payload={...}, response_schema=None)`. Vira evento `adk_request_input` com
  `long_running_tool_ids=[interrupt_id]`.
- `Runner.run_async(...)` devolve os eventos; detecte a pausa com
  `has_request_input_function_call(ev)` e `get_request_input_interrupt_ids(ev)`.
  A mensagem está em `part.function_call.args["message"]`, o id em
  `part.function_call.id`.
- Resume: `part = create_request_input_response(interrupt_id, {"result": "dados"})`
  e chame `Runner.run_async(..., new_message=types.Content(role="user", parts=[part]))`.
- No nó interrompido com `rerun_on_resume=True`, a resposta aparece em
  `ctx.resume_inputs[interrupt_id]` **já desempacotada** (`{"result":"dados"}` → `"dados"`).
  Com `rerun_on_resume=False`, o output do nó vira a resposta (sem re-rodar).

## Sessão persistente (sobrevive a reinício)

- `SqliteSessionService(db_path="var/sessoes.db")` — usa `aiosqlite` (já é dep do
  google-adk). Persiste eventos + state; `get_session(app_name, user_id, session_id)`
  devolve os eventos (a base do resume pós-reinício).
- `Runner(node=workflow, app_name=..., session_service=ss, auto_create_session=True)`
  → `runner.run_async(user_id=..., session_id=..., new_message=types.Content(...))`.

## Agente (LlmAgent) como nó

- `LlmAgent(name=..., model="gemini-2.5-flash", instruction=..., tools=[...],
  output_schema=PedidoEstruturado)` — em nó vira `single_turn` (só consome o
  `node_input`, ignora histórico). O output é validado contra `output_schema`.
- Modelo Gemini lê a chave de `GOOGLE_API_KEY` (AI Studio) via `google-genai`.
- MCP: `McpToolset(connection_params=StreamableHTTPConnectionParams(url="http://localhost:8765/mcp"))`
  — anexe na lista `tools` do agente.

## Retry

- `RetryConfig(max_attempts=..., initial_delay=..., backoff_factor=..., exceptions=[...])`
  retry **por exceção** no nó. Os sistemas Nimbus devolvem status HTTP (503/504),
  não exceção — a política de repetição de escrita fica no cliente httpx (loop),
  não no `RetryConfig`.
