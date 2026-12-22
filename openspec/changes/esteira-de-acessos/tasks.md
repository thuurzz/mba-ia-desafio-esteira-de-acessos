# Tasks — Esteira de acessos da Nimbus

Cada tarefa é verificada por evidência (comando/verificador), não por alegação.

## 1. Scaffold e dependências

- [ ] 1.1 Adicionar ao `pyproject.toml` as dependências da solução: `google-adk==2.2.0` (versão EXATA), `google-genai`, `aiosqlite` (já transitiva do ADK, mas explícita), e um `[project.scripts]` novo para a API (ex. `esteira = "esteira.main:main"`). Não mexer em `dados/`, `nimbus/`, `testes/`.
- [ ] 1.2 Criar `esteira/` (pacote) com esqueleto dos módulos; criar `.env.example` (variáveis SEM segredo: `GOOGLE_API_KEY`, `NIMBUS_SISTEMAS_URL`, `DIRETORIO_MCP_URL`, caminhos de DB); garantir `.env` no `.gitignore`.
  - **Verificação**: `uv sync` sem erro; `git status` mostra só arquivos novos (nenhum segredo); `.env.example` sem valor real.

## 2. Persistência (`esteira/db.py`)

- [ ] 2.1 SQLite via stdlib `sqlite3` em `var/esteira.db`: tabelas `pedidos` (id, texto, situacao, pedido JSON, acessos JSON, session_id, criado_em), `pendencias` (id, pedido_id, interrupt_id, tipo, mensagem, gestor, sensiveis, respondida), `trilha` (id, pedido_id, ts, etapa, detalhe). Funções de repo: criar/listar/atualizar pedido, criar/marcar pendência, apendar trilha.
  - **Verificação**: script de smoke que cria um pedido, uma pendência e uma linha de trilha, reabre o banco e relê tudo.

## 3. Política + e-mail + cliente dos sistemas (`esteira/politica.py`, `esteira/sistemas.py`)

- [ ] 3.1 `politica.py`: `calcular_acessos(politica, time, nivel)` (soma `todos`+`por_time`+`por_nivel`), separação de sensíveis (`infraestrutura`, `deploy-producao`), e `derivar_email(nome)` (primeiro nome + último sobrenome, minúsculas, sem acentos, `@nimbus.dev`). Ler `dados/politica.json` sem importar `nimbus/`.
  - **Verificação**: teste manual — para `(risco, pleno)` a lista bate com a do `nimbus-verificar`; `derivar_email("Carla Mendes") == "carla.mendes@nimbus.dev"`.
- [ ] 3.2 `sistemas.py`: cliente httpx das 4 operações de criação com idempotência (email 409→ok; github `ja_era_membro`; chat `Idempotency-Key`; nuvem GET-before-POST) e de remoção (email/github/chat/nuvem), com retry em `503/504` e logging de cada chamada para a trilha.
  - **Verificação**: subir `nimbus-sistemas`, criar a mesma pessoa duas vezes e conferir via `GET /admin/registro` que nenhuma chamada tem efeito `duplicado`.

## 4. Cliente do diretório (`esteira/diretorio.py`)

- [ ] 4.1 Cliente MCP (lib `mcp`) para `listar_times`, `consultar_time`, `listar_cargos`, `consultar_colaborador` em `http://localhost:8765/mcp`.
  - **Verificação**: chamar `consultar_time("risco")` e confirmar `encontrado=true`; confirmar que `var/diretorio-consultas.log` ganhou uma linha.

## 5. Agente (`esteira/agente.py`)

- [ ] 5.1 `LlmAgent` single_turn, `output_schema=PedidoEstruturado`, `MCPToolset` no diretório, `model="gemini-2.5-flash"` (chave via `GOOGLE_API_KEY`). Instrução: extrair `{tipo, pessoa, time, cargo, nivel}` sem inventar valor faltante.
  - **Verificação**: rodar o agente com "Admissão da Carla Mendes, engenheira de software plena no time de Risco" e conferir o `PedidoEstruturado`; com um texto sem time, conferir `time=null`.

## 6. Workflow (`esteira/workflow.py`)

- [ ] 6.1 Grafo `Workflow` com os nós do design: `interpretar` → `validar` (RequestInput de `dado_faltante`) → roteamento por `tipo` → `aplicar_politica`/`revogar_tudo` → fan-out 4 paralelos → `JoinNode` → `aprovar_sensiveis` (RequestInput de `aprovacao`) → `provisionar_sensiveis` → `finalizar`.
- [ ] 6.2 HITL: `validar` e `aprovar_sensiveis` yield `RequestInput`; resume via `FunctionResponse` (`create_request_input_response`) no `Runner.run_async`.
- [ ] 6.3 Sessão persistente com `SqliteSessionService` em `var/sessoes.db`.
  - **Verificação**: spike end-to-end — abrir admissão sem time → pendência `dado_faltante` → responder → conclui; derrubar/subre a API no meio da aprovação → `GET /pedidos/{id}` ainda mostra a pendência → responder → conclui com sensíveis.

## 7. API (`esteira/api.py`, `esteira/main.py`)

- [ ] 7.1 Rotas do contrato: `POST /pedidos` (201), `POST /pedidos/{id}/respostas` (200/409), `GET /pedidos/{id}` (200/404), `GET /pedidos/{id}/trilha` (200/404), com os campos/códigos exatos.
- [ ] 7.2 `main.py` sobe a API na porta 8000 com um comando (`uv run esteira`).
  - **Verificação**: subir tudo e reproduzir o fluxo do avaliador passo a passo (ver tarefa 9).

## 8. README

- [ ] 8.1 `README.md` com as seções **Arquitetura** (grafo + cada nó + motivo), **Garantias** (para cada uma das 5, o arquivo/trecho de código que a implementa e por que não depende do modelo) e **Como rodar** (pré-requisitos, variáveis do `.env`, comandos para subir os serviços Nimbus e a API).
  - **Verificação**: `git diff --stat` confirma que `dados/`, `nimbus/`, `testes/` não mudaram; o README aponta para arquivos/trechos que existem.

## 9. Validação end-to-end (os 12 passos do avaliador)

- [ ] 9.1 Num clone limpo do fork, rodar `uv sync`, subir os 2 serviços Nimbus e a API, `POST /admin/reset`, e conferir o estado inicial do Marcos.
- [ ] 9.2 Reproduzir os passos 2–11 do fluxo do avaliador (admissão completa; time faltante; time inexistente→novo time; aprovação/recusa da Beatriz; reinício no Tiago + `409` na resposta repetida; falhas chat/nuvem na Renata; desligamento do Marcos; desligamento da Priscila com email fora; trilha do Tiago).
  - **Verificação**: `nimbus-verificar` sai 0 em todos os cenários; `GET /admin/registro` sem efeito `duplicado` e com intervalos sobrepostos; trilha completa.
