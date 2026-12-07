# Resposta a incidentes — meu-bot-de-trading

Data: 2026-12-07 · Baseline v2.3 (A26)

## Quem age

O bot é operado por uma única pessoa (Manoel Victor Duarte). Não há
equipe de plantão nem fornecedor a acionar: quem detecta, contém e
registra é o operador. Se o operador não estiver disponível, o bot
fica parado — nunca continua operando sem supervisão após um
incidente.

## Como detectar

- Alerta no Telegram após 5 erros consecutivos (A28) + gauge de
  último ciclo no `/metrics` local.
- Logs em `bot_trading.py` (o `redact_secrets` mascara as chaves).
- CI vermelho, Dependabot ou CodeQL com alerta novo no repositório.

## Contenção (nesta ordem)

1. **Pare o bot imediatamente** (`Ctrl+C` ou pare o processo /
   container). Em `DRY_RUN` o risco é só de sinal errado; em modo
   real, cada ciclo a mais é uma ordem a mais.
2. **Revogue as chaves da exchange** (Binance) se houver qualquer
   suspeita de vazamento — gere um novo par e atualize o `.env`
   (nunca commite o `.env`).
3. **Cancele as ordens abertas** na exchange (interface web/app)
   antes de qualquer outra ação — uma ordem aberta pode executar
   enquanto você investiga.
4. **Confira o saldo e o extrato** na exchange: ordens executadas,
   valores e horários. Anote tudo antes de tocar em qualquer
   arquivo local.
5. **Não apague os logs nem o `mlflow.db`/`mlruns/`** — são a
   evidência do que aconteceu (o backup é cópia com o bot parado).

## Classificação e prazo

| Severidade | Exemplo | Prazo para conter |
|---|---|---|
| Crítica | Chave vazada, ordem real errada executada, saldo movimentado sem autorização | Imediato (minutos) |
| Alta | Modelo com sinais absurdos, erro em cascata, dependência comprometida | Até 4 h |
| Média | CI vermelho, alerta Dependabot, log com dado sensível | Até 24 h |
| Baixa | Documentação desatualizada, aviso de depreciação | Próxima janela de manutenção |

## Comunicação

- Não há usuários finais nem clientes: a comunicação é o registro
  (abaixo). Se o incidente envolver a exchange, abra o chamado no
  suporte dela com horários, IDs de ordem e valores.
- Se houver dado pessoal de terceiro envolvido (não é o caso deste
  bot — ele não trata dado pessoal), a LGPD exige comunicação à
  ANPD e aos titulares nos prazos legais; registre a avaliação.

## Registro (obrigatório — nenhum incidente some sem registro)

Abra uma issue no repositório com:

- data/hora (America/Sao_Paulo), como foi detectado;
- o que aconteceu (ordens, valores, horários — sem colar chaves);
- contenção aplicada e horário de cada passo;
- causa raiz (quando conhecida) e correção aplicada (commit);
- o que muda para não repetir (teste, alerta, controle novo).

## Pós-incidente

- Retreine o modelo (`train.py`) se o incidente envolver sinal
  errado ou modelo envenenado; não volte a operar com o modelo
  suspeito.
- Rode a suíte completa (`pytest tests/`) + o teste adversário
  antes de religar em modo real.
- Reavalie o `THREAT-MODEL.md` se o incidente revelar um vetor
  novo — o modelo de ameaça é atualizado, não arquivado.
