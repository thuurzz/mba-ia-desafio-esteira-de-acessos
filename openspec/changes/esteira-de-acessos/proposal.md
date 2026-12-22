# Esteira de acessos da Nimbus

## Why

Na Nimbus, admissão e desligamento são maratonas manuais: alguém do RH avisa,
e o time de plataforma cria/remove conta de e-mail, membro de time no GitHub,
membro em canais de chat e papéis na nuvem. No desligamento, o que passa
despercebido vira ex-funcionário com acesso ativo.

A empresa quer um agente que entenda o pedido do RH em texto livre (português)
e converta isso nos acessos exatos previstos pela política — com duas condições
da segurança: (1) o modelo pode **ler** o pedido, mas quem **decide** o que cada
pessoa recebe é a política de acessos; (2) os sistemas caem, demoram e às vezes
gravam-e-respondem-erro, e nada disso pode virar acesso duplicado ou esquecido.

Em uma frase: **o modelo lê o pedido, a política decide o acesso e o código
garante que ele aconteça uma única vez** — com aprovação humana para o que é
sensível.

## What changes

Entrega num fork público do repositório base, tudo na branch `main`:

- Uma **API Python** (FastAPI, `http://localhost:8000`) que segue exatamente o
  contrato do enunciado: `POST /pedidos`, `POST /pedidos/{id}/respostas`,
  `GET /pedidos/{id}`, `GET /pedidos/{id}/trilha`.
- Um **agente** (Google ADK + Gemini) que interpreta o pedido livre e consulta o
  diretório da empresa **pelo servidor MCP** (`http://localhost:8765/mcp`).
- Um **workflow** (ADK) que aplica a política **em código**, provisiona os quatro
  sistemas **em paralelo** e espera aprovação do gestor para o que é sensível.
- Uma **trilha de auditoria** por pedido, persistente a reinício da API.
- Um **README** com Arquitetura, Garantias e Como rodar, apontando arquivos e
  trechos que existem.

### Arquitetura em uma frase

`FastAPI (contrato) → ADK Runner (agente interpreta via MCP → política em código → 4 ramos paralelos idempotentes → aprovação do gestor no sensível) → SQLite (pedidos/pendências/trilha)`.

### As cinco garantias

1. **Quem decide acesso é a política** — a lista de acessos é calculada em código
   a partir de `dados/politica.json`; o modelo não escolhe, não acrescenta, não
   remove.
2. **Nada sensível sem o gestor** — acessos marcados como sensíveis ficam
   pendentes de aprovação do gestor do time (via API), os não-sensíveis são
   criados enquanto isso, e a pendência sobrevive a reinício da API.
3. **Cada acesso acontece uma vez só** — idempotência por sistema (e-mail 409,
   GitHub `ja_era_membro`, chat `Idempotency-Key`, nuvem GET-before-POST), sem
   nunca produzir efeito `duplicado` no registro.
4. **Os quatro sistemas em paralelo** — grafo de workflow com ramos paralelos e
   junção; o pedido só conclui quando todos terminam.
5. **Desligamento não deixa sobra** — revoga todos os acessos nos quatro
   sistemas (inclusive sensíveis) sem tocar em ninguém mais.

## Non-goals

- Interface visual — a entrega é só a API.
- Autenticação — o RH chama a API e o gestor responde pela mesma rota.
- Mudança de time/cargo/nível de quem já está ativo.
- Readmitir alguém já desligado, ou admitir quem já está ativo no diretório.
- Reinício da API **no meio** da criação de acessos (o reinício só é testado
  enquanto o pedido espera resposta humana).
- Notificação real para as pessoas envolvidas.
- Dois pedidos processados ao mesmo tempo (o avaliador abre um por vez).
- Testes automatizados, avaliações (evals) e deploy.
