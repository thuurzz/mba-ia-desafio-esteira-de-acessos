# API da esteira de acessos

## ADDED Requirements

### Requirement: Abrir pedido

O endpoint `POST /pedidos` recebe um pedido do RH em texto livre e inicia a
esteira. A resposta é imediata quando o pedido conclui ou quando ele para
aguardando uma resposta humana.

#### Scenario: Admissão completa conclui sem pendência

- **GIVEN** os sistemas da Nimbus e o diretório estão no ar
- **WHEN** o RH chama `POST /pedidos` com `{"texto": "Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03."}`
- **THEN** a resposta tem status `201` com `pedido_id`, `situacao` igual a `concluido` e `pendencia` igual a `null`

#### Scenario: Pedido sem o time gera pendência de dado faltante

- **GIVEN** um pedido de admissão que não informa o time
- **WHEN** o RH chama `POST /pedidos`
- **THEN** a resposta tem status `201`, `situacao` igual a `aguardando_resposta` e `pendencia.tipo` igual a `dado_faltante` com uma `mensagem` perguntando o dado
- **AND** nenhum acesso foi criado nos sistemas

### Requirement: Formato do objeto de pedido

As três rotas de pedido (`POST /pedidos`, `POST /pedidos/{id}/respostas` e
`GET /pedidos/{id}`) devolvem sempre o mesmo objeto com cinco campos.

#### Scenario: Objeto completo no GET

- **WHEN** consulta `GET /pedidos/{id}` de um pedido concluído
- **THEN** o corpo traz `pedido_id`, `situacao`, `pendencia`, `pedido` (com `tipo`, `pessoa`, `time`, `cargo`, `nivel`) e `acessos` (com `criados` e `revogados`)

#### Scenario: Pendência de aprovação identifica o gestor

- **GIVEN** um pedido com acesso sensível aguardando aprovação
- **WHEN** consulta o pedido
- **THEN** `pendencia.tipo` é `aprovacao` e `pendencia` traz o gestor responsável e os acessos sensíveis em questão

### Requirement: Responder pendência

O endpoint `POST /pedidos/{id}/respostas` devolve a resposta humana (dado
faltante ou decisão do gestor) e retoma a esteira.

#### Scenario: Resposta a pendência inexistente

- **WHEN** responde uma pendência com `pendencia_id` que não existe naquele pedido
- **THEN** a resposta tem status `409`

#### Scenario: Responder de novo a mesma pendência

- **GIVEN** uma pendência que já foi respondida
- **WHEN** responde a mesma pendência novamente
- **THEN** a resposta tem status `409` e nada muda nos sistemas

### Requirement: Pedido inexistente

Rotas com `{pedido_id}` respondem `404` quando o pedido não existe.

#### Scenario: GET de pedido desconhecido

- **WHEN** consulta `GET /pedidos/{id}` com um id inexistente
- **THEN** a resposta tem status `404`

### Requirement: Situações possíveis

O campo `situacao` assume somente `aguardando_resposta`, `concluido` ou
`falhou`; `pendencia` é `null` quando não há nada esperando; `pendencia.tipo`
assume `dado_faltante` ou `aprovacao`.

#### Scenario: Valores válidos de situação

- **WHEN** um pedido é aberto, consultado e respondido ao longo do fluxo
- **THEN** `situacao` sempre pertence a `{aguardando_resposta, concluido, falhou}`
- **AND** `pendencia` é `null` quando `situacao` não é `aguardando_resposta`
