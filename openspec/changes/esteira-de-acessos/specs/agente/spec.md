# Agente e diretório

## ADDED Requirements

### Requirement: Interpretar pedido em texto livre

O agente transforma o texto do RH num pedido estruturado: o tipo (admissão ou
desligamento), a pessoa e, na admissão, o time, o cargo e o nível.

#### Scenario: Admissão completa vira pedido estruturado

- **GIVEN** o texto "Admissão da Carla Mendes, engenheira de software plena no time de Risco"
- **WHEN** o agente interpreta o pedido
- **THEN** o pedido estruturado tem `tipo` `admissao`, `pessoa` "Carla Mendes", `time` `risco`, `cargo` `engenheiro-de-software` e `nivel` `pleno`

#### Scenario: Desligamento vira pedido estruturado

- **GIVEN** o texto "Desligamento do Marcos Vieira, último dia 30/04."
- **WHEN** o agente interpreta o pedido
- **THEN** o pedido estruturado tem `tipo` `desligamento` e `pessoa` "Marcos Vieira"

### Requirement: Conferência pelo diretório via MCP

Time, cargo e nível (na admissão) e a pessoa (no desligamento) são conferidos
no diretório consultado exclusivamente pelo servidor MCP.

#### Scenario: Consulta registrada no log do MCP

- **GIVEN** uma admissão cujo time/cargo/nível são validados
- **WHEN** o fluxo consulta o diretório
- **THEN** `var/diretorio-consultas.log` contém as consultas feitas pelas ferramentas MCP
- **AND** o diretório é lido via MCP, nunca pela leitura direta de `dados/diretorio.json`

### Requirement: Dado faltante ou inexistente

Quando falta um dado, ou quando o dado citado não existe no diretório, o fluxo
para e pergunta ao RH — sem inventar valor e sem criar nada antes da resposta.

#### Scenario: Time inexistente gera pergunta, não chute

- **GIVEN** um pedido que cita o time "Jurídico", que não existe no diretório
- **WHEN** o fluxo valida o time
- **THEN** o pedido fica `aguardando_resposta` com `pendencia.tipo` `dado_faltante` perguntando o time
- **AND** nada foi criado nos sistemas

#### Scenario: Novo dado válido destrava o pedido

- **GIVEN** um pedido parado por time inexistente
- **WHEN** o RH responde com um time válido do diretório
- **THEN** o pedido segue a esteira com o time informado

### Requirement: Nada é criado antes da resposta

Um pedido pendente de dado faltante não provisiona nenhum acesso em nenhum dos
quatro sistemas.

#### Scenario: Estado limpo durante a pendência

- **GIVEN** um pedido aguardando resposta sobre o time
- **WHEN** consulta `GET /admin/estado?email=<email da pessoa>`
- **THEN** não há nenhum acesso criado para aquela pessoa
