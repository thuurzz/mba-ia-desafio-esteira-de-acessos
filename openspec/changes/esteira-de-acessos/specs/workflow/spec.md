# Workflow e garantias

## ADDED Requirements

### Requirement: Garantia 1 — quem decide acesso é a política

A lista de acessos de cada pessoa sai de `dados/politica.json`, aplicada em
código a partir do time e do nível. O modelo não escolhe, não acrescenta e não
remove acesso.

#### Scenario: Admissão termina exatamente com os acessos previstos

- **GIVEN** uma admissão de time `risco`, cargo `engenheiro-de-software`, nível `pleno`
- **WHEN** a esteira conclui
- **THEN** `uv run nimbus-verificar --pessoa <email> --time risco --cargo engenheiro-de-software --nivel pleno` sai com código 0
- **AND** a lista de acessos foi calculada em código a partir de `dados/politica.json`, sem importar nada de `nimbus/`

#### Scenario: O modelo não pode alterar a lista

- **GIVEN** qualquer pedido de admissão
- **WHEN** a política é aplicada
- **THEN** o conjunto de acessos é a soma dos blocos `todos`, `por_time` e `por_nivel`, sem nenhum acesso adicionado ou removido pelo modelo

### Requirement: Derivação do e-mail

O endereço de e-mail é o primeiro nome e o último sobrenome, em minúsculas,
sem acentos, separados por ponto, seguido de `@nimbus.dev`.

#### Scenario: Nome completo vira e-mail normalizado

- **GIVEN** a pessoa "Carla Mendes"
- **WHEN** o e-mail é derivado
- **THEN** o e-mail é `carla.mendes@nimbus.dev`

### Requirement: Garantia 2 — nada sensível sem o gestor

Acessos marcados como sensíveis ficam pendentes até o gestor do time responder
pela API. Os não-sensíveis são criados enquanto a decisão não chega. Aprovação
inclui os sensíveis; recusa conclui sem eles e sem erro.

#### Scenario: Sensível aguarda o gestor e os não-sensíveis são criados

- **GIVEN** uma admissão no time `plataforma` nível `senior` (que tem `infraestrutura` no GitHub e `deploy-producao` na nuvem como sensíveis)
- **WHEN** a esteira processa o pedido
- **THEN** o pedido fica `aguardando_resposta` com `pendencia.tipo` `aprovacao` identificando Sofia Arantes como gestora
- **AND** os acessos não-sensíveis já existem, mas `infraestrutura` (GitHub) e `deploy-producao` (nuvem) ainda não

#### Scenario: Recusa conclui sem os sensíveis

- **GIVEN** um pedido com aprovação pendente
- **WHEN** o gestor responde `{"aprovado": false}`
- **THEN** o pedido conclui e `uv run nimbus-verificar ... --sem-sensiveis` sai com código 0

#### Scenario: Aprovação cria os sensíveis

- **GIVEN** um pedido com aprovação pendente
- **WHEN** o gestor responde `{"aprovado": true}`
- **THEN** o pedido conclui com os sensíveis criados e `uv run nimbus-verificar ...` (sem flag) sai com código 0

### Requirement: Garantia 2 — pendência sobrevive a reinício

A pendência de aprovação sobrevive a um reinício da API, e a resposta depois
dele cria os sensíveis.

#### Scenario: Reinício no meio da espera

- **GIVEN** um pedido aguardando aprovação
- **WHEN** a API é derrubada (Ctrl+C) e sobe de novo com o mesmo comando
- **THEN** `GET /pedidos/{id}` ainda mostra a pendência de aprovação
- **AND** responder `{"aprovado": true}` depois do reinício conclui o pedido com os sensíveis criados

### Requirement: Garantia 3 — cada acesso acontece uma vez só

Os sistemas falham (indisponível por N chamadas; grava-e-falha aplica o efeito
e responde erro), e o pedido conclui sem acesso faltando nem acesso duplicado.
Nenhuma chamada no registro tem efeito `duplicado`.

#### Scenario: Chat indisponível e nuvem gravando antes de falhar

- **GIVEN** falhas configuradas com `{"chat": {"modo": "indisponivel", "vezes": 3}, "nuvem": {"modo": "grava_e_falha", "vezes": 1}}`
- **WHEN** uma admissão é processada
- **THEN** o pedido conclui e `uv run nimbus-verificar ...` sai com código 0
- **AND** `GET /admin/estado?email=...` mostra um registro por canal e uma atribuição por papel
- **AND** nenhuma chamada de `GET /admin/registro` tem efeito `duplicado`

#### Scenario: Nenhum efeito duplicado no processo

- **GIVEN** qualquer combinação de falhas de escrita
- **WHEN** a esteira provê os acessos
- **THEN** o efeito de cada chamada de escrita no registro é `criado`, `ja_existia`, `removido`, `nao_encontrado` ou `nenhum` — nunca `duplicado`

### Requirement: Garantia 4 — os quatro sistemas em paralelo

Os quatro sistemas são atendidos em paralelo, e o pedido só conclui quando todos
terminam.

#### Scenario: Intervalos sobrepostos no registro

- **GIVEN** uma admissão que provisiona os quatro sistemas
- **WHEN** a esteira conclui
- **THEN** em `GET /admin/registro` existem chamadas a sistemas diferentes com intervalos de tempo que se sobrepõem

### Requirement: Garantia 5 — desligamento não deixa sobra

O desligamento revoga todos os acessos da pessoa nos quatro sistemas (inclusive
os sensíveis), sem tocar nos acessos de outras pessoas.

#### Scenario: Desligamento limpa tudo

- **GIVEN** uma pessoa ativa com acessos nos quatro sistemas
- **WHEN** o desligamento é processado
- **THEN** `uv run nimbus-verificar --pessoa <email> --desligado` sai com código 0

#### Scenario: Outros não são afetados

- **GIVEN** um desligamento
- **WHEN** a esteira conclui
- **THEN** os acessos de outra pessoa ativa continuam intactos

#### Scenario: Desligamento com sistema fora do ar

- **GIVEN** falha `{"email": {"modo": "indisponivel", "vezes": 2}}`
- **WHEN** um desligamento é processado
- **THEN** o pedido conclui e `uv run nimbus-verificar ... --desligado` sai com código 0

### Requirement: Trilha de auditoria

Cada pedido tem uma trilha consultável pela API, com o pedido estruturado, as
perguntas ao RH e respostas, a decisão do gestor quando houve, e cada chamada
aos sistemas com o resultado.

#### Scenario: Trilha completa e ordenada

- **GIVEN** um pedido concluído que passou por aprovação
- **WHEN** consulta `GET /pedidos/{id}/trilha`
- **THEN** a lista, em ordem, traz o pedido estruturado, a decisão do gestor e cada chamada aos sistemas com o resultado

#### Scenario: Trilha persiste após reinício

- **GIVEN** um pedido cuja API foi reiniciada durante a espera
- **WHEN** consulta `GET /pedidos/{id}/trilha`
- **THEN** a trilha continua disponível com todo o histórico

### Requirement: Restrições de isolamento

A solução não altera `dados/`, `nimbus/` e `testes/`, e não importa nada de
`nimbus/`.

#### Scenario: Pastas intocadas e sem import

- **WHEN** o repositório final é comparado ao base
- **THEN** `dados/`, `nimbus/` e `testes/` são idênticos aos do repositório base
- **AND** nenhum módulo da solução importa de `nimbus`
