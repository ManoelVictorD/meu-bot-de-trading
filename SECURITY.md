# Política de Segurança — meu-bot-de-trading

## Versões suportadas

| Versão | Suporte |
| ------ | ------- |
| `main` (versão atual em desenvolvimento) | ✅ Suportada — correções de segurança são aplicadas aqui |
| Versões anteriores / tags | ❌ Não há releases publicadas; use sempre a `main` atualizada |

O projeto ainda não possui releases versionadas. Quando houver tags de
release, esta tabela passará a listar as séries suportadas.

## Reportando uma vulnerabilidade

**Não abra uma issue pública para reportar uma vulnerabilidade de
segurança.** Issues públicas expõem o problema antes de haver correção —
e, neste projeto, uma falha pode significar perda de dinheiro real.

Em vez disso, use o fluxo privado do GitHub:

1. Acesse a aba **Security** do repositório
   (`ManoelVictorD/meu-bot-de-trading`).
2. Clique em **Report a vulnerability** (GitHub Security Advisories).
3. Descreva a vulnerabilidade com o máximo de detalhe: onde está, como
   reproduzir, qual o impacto (ex.: vazamento de chave, execução de
   ordem indevida, bypass do DRY_RUN) e, se souber, uma sugestão de
   correção.

O que acontece depois:

- **Confirmação de recebimento em até 72 horas.**
- A vulnerabilidade será investigada em privado; se confirmada, uma
  correção será preparada e publicada antes de qualquer divulgação.
- Você será creditado na divulgação (a menos que prefira anonimato).
- Não divulgue a vulnerabilidade publicamente até que a correção esteja
  publicada e o advisory seja tornado público.

Se você não conseguir usar o GitHub Security Advisories (ex.: sem conta
no GitHub), abra uma issue **sem detalhes técnicos** pedindo um canal
privado de contato — e aguarde a resposta antes de compartilhar
qualquer detalhe.

## Escopo de segurança

### Chaves de API da Binance

- As chaves (`BINANCE_API_KEY` / `BINANCE_API_SECRET`) vivem **somente**
  em variáveis de ambiente (arquivo `.env`, carregado via
  `python-dotenv`). **Nunca** commite o `.env` nem cole chaves em
  issues, PRs, logs ou mensagens.
- O `.env` está no `.gitignore`. O `.env.example` contém apenas
  placeholders — nunca valores reais.
- **Padrão seguro:** o bot opera em testnet (`BINANCE_TESTNET=true`) e
  em DRY_RUN (`DRY_RUN=true`). Dinheiro real exige as duas mudanças
  explícitas no `.env`.
- **Permissões da chave:** crie a chave **sem permissão de saque
  (withdrawals)**, de preferência com IP fixo e apenas "Spot & Margin
  Trading". Uma chave vazada sem saque limita o dano a operações de
  trading — ainda grave, mas sem drenagem direta da conta.
- **Rotação:** se uma chave for exposta (commit acidental, log, print),
  **revogue-a imediatamente** no painel da Binance e gere outra.
  Depois, limpe o histórico do Git se o valor chegou a ser commitado
  (a rotação sozinha não apaga o valor do histórico).

### Tokens do Telegram

- `TELEGRAM_BOT_TOKEN` segue as mesmas regras das chaves da Binance:
  só via ambiente, nunca commitado, rotação imediata via @BotFather se
  exposto.
- O token permite enviar mensagens como o bot — não dá acesso à conta
  da Binance nem ao servidor onde o bot roda, mas deve ser tratado
  como segredo da mesma forma.

### Arquivo do modelo (`lstm_model_advanced.h5`)

- O modelo é um artefato binário versionado no Git (657 KB — ver a
  decisão registrada em `docs/architecture.md`, §4.4). Ele **não contém
  credenciais** por construção, mas é um artefato de execução: um `.h5`
  substituído maliciosamente poderia alterar o comportamento do bot.
- Trate o `.h5` como código: só aceite mudanças nele via PR revisado,
  e valide um modelo retreinado em DRY_RUN antes de operar com ele.
- `model.load_model()` valida a arquitetura (entrada `(90, 3)`, saída
  `1`) na abertura e rejeita arquivos incompatíveis — mas isso não é
  verificação de autenticidade: não execute `.h5` de origem desconhecida.

### Logs

- Os logs (`bot.log` e console) passam pelo `SecretRedactingFilter`
  (`utils.py`), que mascara os valores dos segredos antes da emissão.
  Mesmo assim, **não publique logs completos** em issues públicas sem
  revisá-los — a redação cobre os segredos conhecidos do ambiente,
  não valores arbitrários que alguém possa ter colado numa mensagem.

### Dependências

- As dependências são fixadas em `requirements.txt` e atualizadas via
  Dependabot (`.github/dependabot.yml`, semanal). Vulnerabilidades
  conhecidas em dependências são tratadas como vulnerabilidades do
  projeto — reporte pelo mesmo canal acima.
- O CI roda Bandit, Semgrep, CodeQL e Gitleaks a cada push/PR
  (`.github/workflows/ci.yml`).

## O que NÃO é considerado vulnerabilidade

- O bot operar com dinheiro real quando o operador configurou
  explicitamente `DRY_RUN=false` e `BINANCE_TESTNET=false` — é o
  comportamento documentado, não um bug.
- Perdas de trading decorrentes da estratégia ou do modelo (sinal
  errado, stop atingido, mercado lateral) — risco de mercado, não
  falha de segurança.
- O fail-open documentado de `validate_order` (ordem enviada sem
  validação de mínimo quando os limites do par não carregam) — risco
  conhecido, registrado em `docs/architecture.md` (§4.3); a exchange
  rejeita a ordem abaixo do mínimo.
