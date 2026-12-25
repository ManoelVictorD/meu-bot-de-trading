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

1. Abra um advisory privado em
   `https://github.com/ManoelVictorD/meu-bot-de-trading/security/advisories/new`
   (ou, no repositório, aba **Security** → **Report a vulnerability**).
2. Descreva a vulnerabilidade com o máximo de detalhe: onde está, como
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

### Modelo registrado (MLflow)

- O modelo LSTM **não** é mais versionado no Git: o `.h5` antigo foi
  removido do repositório (2026-12-05, P1) e o modelo vive no registro
  local do MLflow (`lstm-btc-usdt`, alias `champion`, em `./mlruns`).
  O blob do `.h5` continua no histórico do Git — ele **não contém
  credenciais** por construção, mas é um artefato de execução.
- Trate o modelo como código: só aceite um novo treino após validação
  em DRY_RUN, e compare a avaliação registrada (`val_loss`, `val_mae`,
  `val_rmse`) com a versão anterior antes de confiar no novo `champion`.
- `model_registry.load_model()` valida a arquitetura (entrada
  `(90, 3)`, saída `1`) na abertura e rejeita modelos incompatíveis —
  mas isso não é verificação de autenticidade: não carregue modelo de
  origem desconhecida, nem aponte `MODEL_URI` para um registro que você
  não controla.
- Ver o modelo de ameaça (`docs/THREAT-MODEL.md`, kill chain KC-2:
  modelo envenenado) e o runbook (`docs/runbook-chaves.md`).

### Logs

- Os logs (`bot.log` e console) passam pelo `SecretRedactingFilter`
  (`utils.py`), que mascara os valores dos segredos antes da emissão.
  Mesmo assim, **não publique logs completos** em issues públicas sem
  revisá-los — a redação cobre os segredos conhecidos do ambiente,
  não valores arbitrários que alguém possa ter colado numa mensagem.

### Rede (camadas adicionais 2026-12-06)

- O servidor `/metrics` (Prometheus, desabilitado por padrão) escuta
  **só em `127.0.0.1`** — nunca em `0.0.0.0`: as métricas não ficam
  expostas na rede local.
- As conexões CCXT com a Binance têm `enableRateLimit: True` e
  timeout explícito de 10 s (`exchange_connector.py`,
  `data_handler.py`): nenhuma chamada à exchange fica pendurada
  indefinidamente.

### Dependências

- As dependências são fixadas em `requirements.txt` e atualizadas via
  Dependabot (`.github/dependabot.yml`, semanal). Vulnerabilidades
  conhecidas em dependências são tratadas como vulnerabilidades do
  projeto — reporte pelo mesmo canal acima.
- O CI roda Bandit, Semgrep, CodeQL, Gitleaks e Trivy (imagem Docker)
  a cada push/PR (`.github/workflows/ci.yml`).
- **CVE-2026-137940 (Pillow, 2026-12-25):** o CVE afeta Pillow até
  13.0.0, na divisão e no módulo do `ImageMath` com operando -1 sobre
  imagem de modo `I` de TIFF forjado, derrubando o processo. Em
  2026-12-25 não há versão corrigida publicada: 13.0.0 é a última no
  PyPI. Mitigação aplicada: nenhum módulo do projeto importa `PIL`,
  pois o Pillow é só transitivo de matplotlib e tensorboard, com
  guarda executável em `tests/test_pillow_imagemath_guard.py`
  reprovando qualquer uso de `PIL` ou `ImageMath`. O pip-audit ignora
  só este CVE e o script `scripts/check_pillow_patch_disponivel.py`
  reprova o CI assim que sair Pillow mais novo, até o pin subir e o
  ignore ser removido.
- Modelo de ameaça e runbook operacional: `docs/THREAT-MODEL.md` e
  `docs/runbook-chaves.md` (criação sem saque, whitelist de IP,
  rotação a cada 90 dias, kill-switch, resposta a incidente).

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
