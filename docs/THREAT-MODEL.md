# Modelo de Ameaça — meu-bot-de-trading

> Modelo de ameaça do bot de trading BTC/USDT na Binance, no formato
> usado pelo OWASP Threat Dragon (ativos, atores, fluxos de dados,
> ameaças STRIDE e mitigações), aplicado ao código real deste repositório
> (2026-12-05, P1). A joia da coroa é a **chave da API Binance**: quem a
> possui pode operar (e, se mal configurada, sacar) os fundos da conta.
> O runbook operacional das chaves está em `docs/runbook-chaves.md`.
>
> Método (how-to-secure-anything): boas práticas → adversários →
> políticas → modelo de segurança → melhorar → encontrar vulns →
> garantia. Kill chains seguem o MITRE ATT&CK: cada etapa da cadeia
> tem um controle.

---

## 1. Escopo e ativos (joias da coroa)

| # | Ativo | Valor / impacto se comprometido |
|---|---|---|
| A1 | Chave da API Binance (`BINANCE_API_KEY` + `BINANCE_API_SECRET`) | **Crítico.** Permite operar na conta. Se tiver permissão de saque, permite drenar fundos. |
| A2 | Fundos da conta Binance (spot BTC/USDT) | **Crítico.** Perda financeira direta; o capital padrão é pequeno, mas a chave não sabe disso. |
| A3 | Token do bot do Telegram + `TELEGRAM_CHAT_ID` | Alto. Permite enviar mensagens como o bot (alertas falsos, phishing do operador) e ler o chat. |
| A4 | Modelo LSTM registrado (`lstm-btc-usdt`, MLflow local) | Médio. Um modelo trocado gera sinais errados (operações ruins) — envenenamento de modelo. |
| A5 | Estado da posição (SQLite local, por modo) + logs (`bot.log`) | Médio. Logs podem vazar chaves se a redação falhar. Posição/intenções persistidas (`position_store.py`, WAL + synchronous=FULL) e reconciliação fail-closed na inicialização (ver §10): restart retoma stop/take, adota ordem órfã em vez de duplicar e não envia nada enquanto a consulta à exchange falhar. |
| A6 | Código-fonte e histórico do Git | Médio. Vazamento de chave no histórico compromete a chave para sempre (é preciso revogar, não apagar). |

Fora de escopo: a segurança da própria Binance, do Telegram e do GitHub
(a confiança neles é assumida); a segurança física da máquina do operador.

## 2. Atores

| Ator | Capacidade |
|---|---|
| Operador (Manoel) | Dono das chaves; único com acesso ao `.env` e à conta Binance. |
| Atacante remoto oportunista | Varre o GitHub e a internet por chaves vazadas; testa credenciais. |
| Atacante com acesso à máquina | Lê arquivos locais (`.env`, `mlruns/`, `bot.log`) — exige comprometer o host. |
| Dependência comprometida | Um pacote do `requirements.txt` com código malicioso roda com os privilégios do bot. |
| Exchange / rede | Respostas da API podem ser observadas ou adulteradas se o TLS falhar (MITM). |

## 3. Fluxos de dados (diagrama)

```text
                    ┌──────────────────┐
                    │  Operador        │
                    │  (.env, chaves)  │
                    └───────┬──────────┘
                            │ 1. chaves via env
                            ▼
┌──────────────┐   2. candles/ordens (TLS)   ┌─────────────────────┐
│  Binance API │ ◄─────────────────────────► │  bot_trading.py     │
│  (CCXT)      │                             │  + exchange_connector│
└──────────────┘                             └──────┬──────────────┘
                                                    │ 3. snapshot (fila SQLite)
                                                    ▼
                                             ┌──────────────┐
                                             │  pipeline    │
                                             │  (SQLite)    │
                                             └──────┬───────┘
                                                    │ 4. janela (90,3)
                                                    ▼
                                             ┌──────────────┐
                                             │  LSTM (MLflow│
                                             │  registry)   │
                                             └──────┬───────┘
                                                    │ 5. sinal BUY/SELL/HOLD
                                                    ▼
                                             ┌──────────────┐
                                             │  strategy.py │
                                             │  (sizing/SL) │
                                             └──────┬───────┘
                                                    │ 6. alertas
                                                    ▼
                                             ┌──────────────┐
                                             │  Telegram    │
                                             └──────────────┘
```

Fronteiras de confiança: (a) processo do bot ↔ Binance (TLS + chave);
(b) processo ↔ Telegram (TLS + token); (c) disco local (`.env`, SQLite,
`mlruns/`, `bot.log`) ↔ qualquer outro processo/usuário da máquina;
(d) repositório Git ↔ mundo (tudo aqui é público).

## 4. Ameaças (STRIDE) e mitigações

### 4.1 Spoofing (falsificação de identidade)

| # | Ameaça | Mitigação (código / processo) | Residual |
|---|---|---|---|
| S1 | Atacante usa chave vazada para operar como o bot | Chaves só via env; nunca no código nem no Git (verificado por Gitleaks em CI + pickaxe no histórico, 2026-12-05). Whitelist de IP na Binance. | Baixo — depende da chave não vazar e do IP fixo. |
| S2 | Telegram falso envia alerta de "erro" para induzir ação do operador | Token só via env; o bot só envia para o `TELEGRAM_CHAT_ID` fixo; o operador nunca executa ordem por mensagem. | Baixo. |

### 4.2 Tampering (adulteração)

| # | Ameaça | Mitigação | Residual |
|---|---|---|---|
| T1 | Modelo LSTM trocado no registro local → sinais errados | Registro local (`./mlruns`) com permissão do usuário; `load_model` valida input/output `(90,3)→1`; treino novo exige rodar `train.py` localmente. Não há assinatura do modelo (aceito — ver §6). | Médio — quem escreve em `mlruns/` troca o modelo. |
| T2 | Candles adulterados em trânsito (MITM) → sinal errado | TLS da CCXT (Certifi); sem HTTP puro em lugar nenhum. | Baixo. |
| T3 | Fila SQLite adulterada → janela de features falsa | SQLite local, permissão do usuário; a fila só é lida pelo próprio processo. | Baixo. |
| T4 | Dependência comprometida (supply chain) | Versões fixadas em `requirements.txt`; Dependabot; Trivy no CI (imagem); Bandit/Semgrep/CodeQL no CI; SBOM CycloneDX gerado como artefato do CI (job `sbom`). | Médio — não há hash-pinning (`pip hash-checking`). |

### 4.3 Repudiation (negação)

| # | Ameaça | Mitigação | Residual |
|---|---|---|---|
| R1 | "Eu não enviei essa ordem" — sem trilha de auditoria | Logs com timestamp UTC em ms + id da ordem (ver `bot_trading.py`); Telegram registra abertura/fechamento. | Baixo — log local pode ser apagado por quem tem acesso à máquina. |

### 4.4 Information Disclosure (vazamento de informação)

| # | Ameaça | Mitigação | Residual |
|---|---|---|---|
| I1 | Chave aparece em log | `SecretRedactingFilter` mascara os valores do ambiente em console e arquivo (ver `utils.py`); testes cobrem a redação. | Baixo — a redação é por valor literal; um segredo formatado diferente (ex.: quebrado em duas partes) não seria mascarado. |
| I2 | Chave commitada no Git | `.env` no `.gitignore`; `.env.example` só com placeholders; Gitleaks em CI (histórico completo); varredura pickaxe do histórico em 2026-12-05: 0 segredos. | Baixo. |
| I3 | Chave na imagem Docker | `.dockerignore` exclui `.env`, `mlruns/`, `*.sqlite3`; chaves entram por `--env-file` em runtime; Trivy escaneia a imagem no CI. | Baixo. |
| I4 | Chave em variável de ambiente visível a outros processos | Aceito: o `.env` é lido por `load_dotenv()` no processo do bot; a máquina é de uso pessoal. | Médio — documentado como aceito. |

### 4.5 Denial of Service (negação de serviço)

| # | Ameaça | Mitigação | Residual |
|---|---|---|---|
| D1 | Rate limit da Binance derruba o loop | `enableRateLimit` no CCXT; cache-aside (TTL 90 s) reduz chamadas; o loop nunca morre por erro transitório (tenta no próximo ciclo). | Baixo. |
| D2 | Processo morre sem ninguém notar | 5 erros consecutivos → alerta no Telegram; desligamento limpo cancela ordem pendente. Sem supervisor externo (systemd) — aceito por enquanto. | Médio — sem supervisão externa, uma morte silenciosa do processo não é notada até o operador olhar os logs. |

### 4.6 Elevation of Privilege (elevação de privilégio)

| # | Ameaça | Mitigação | Residual |
|---|---|---|---|
| E1 | Chave com permissão de saque → drenagem de fundos | **Regra de não-retirada**: a chave é criada SEM permissão de saque (ver runbook); o bot nunca chama endpoint de saque. | Baixo — depende da criação correta da chave (verificação no runbook). |
| E2 | DRY_RUN/mainnet invertidos por engano → dinheiro real | Padrões seguros (`DRY_RUN=true`, `BINANCE_TESTNET=true`); dinheiro real exige duas mudanças explícitas no `.env`; o bot registra MAINNET em WARNING a cada inicialização. | Baixo. |
| E3 | Container roda como root → escape compromete o host | Dockerfile usa usuário `bot` (uid 10001, non-root); base mínima (slim). | Baixo. |

### 4.7 Sondagem silenciosa do repositório — canary token (A49)

- **A49 (canary tokens):** PLANTADA 11/12 — URL: https://canarytokens.com/stuff/tags/wuixwnovwp1khcqfcbk1iipa7/submit.aspx, alerta para victorduarterabelo@gmail.com (tipo URL, nunca credencial). Se a URL for acessada, um alerta vai para o e-mail de monitoramento.

## 5. Kill chains (as duas cadeias que importam)

### KC-1 — Chave vazada → abuso da API → drenagem de fundos

```text
chave vaza (Git/log/imagem)
  → [C1: Gitleaks em CI + redação em logs + .dockerignore] bloqueia o vazamento
  → atacante tenta operar de outro IP
  → [C2: whitelist de IP na Binance] bloqueia o uso
  → atacante tenta sacar
  → [C3: sem permissão de saque] bloqueia a drenagem
  → operador detecta (alerta de ordem desconhecida / log)
  → [C4: kill-switch — revogar a chave, DRY_RUN=true] encerra a cadeia
```

### KC-2 — Modelo envenenado → sinais errados → operações ruins

```text
atacante escreve em mlruns/ (acesso local) ou treino com dados ruins
  → [C1: validação de shape (90,3)→1 em load_model] bloqueia modelo incompatível
  → [C2: avaliação registrada (val_loss/val_mae/val_rmse) por versão] permite
       comparar o campeão novo com o anterior antes de confiar
  → [C3: DRY_RUN + testnet por padrão] limita o dano a simulação
  → operador valida em DRY_RUN antes de operar (processo documentado no README)
```

## 6. Riscos aceitos (explicitamente)

| # | Risco aceito | Por quê |
|---|---|---|
| RA-1 | Sem assinatura/verificação criptográfica do modelo registrado | O registro é local, no disco do operador; assinar adicionaria complexidade sem ameaça realista hoje. Reavaliar se o tracking for remoto. |
| RA-2 | Sem hash-pinning das dependências (o SBOM agora é gerado como artefato do CI, job `sbom`) | Versões fixadas + Dependabot + Trivy + SBOM cobrem o essencial; hash-pinning é P2. |
| RA-3 | Sem supervisor externo (systemd) do processo | O bot é operado manualmente; o alerta de 5 erros consecutivos cobre a detecção. |
| RA-4 | Chave visível nas variáveis de ambiente do processo | Padrão do ecossistema Python; a máquina é pessoal. |
| RA-5 | Fail-open em `validate_order` (ordem enviada sem validação de mínimo quando os limites não carregam) | Documentado em `docs/architecture.md` §4.3; a exchange rejeitaria a ordem. |

## 7. Controles por camada (resumo)

| Camada | Controles |
|---|---|
| Código | Redação de segredos em logs; validação de ordens; DRY_RUN/testnet por padrão; validação de shape do modelo. |
| Dependências | Versões fixadas; Dependabot; Trivy (imagem); Bandit/Semgrep/CodeQL em CI. |
| Segredos | Só via env; Gitleaks (histórico completo) em CI; `.dockerignore`; runbook de rotação. |
| Exchange | Chave sem saque; whitelist de IP; só Spot & Margin Trading. |
| Operação | Kill-switch (revogar + DRY_RUN); alertas no Telegram; logs UTC em ms. |

## 8. Como reproduzir no OWASP Threat Dragon

Este documento é a versão legível do modelo. Para a versão visual
(diagrama arrastável), recrie no
[OWASP Threat Dragon](https://owasp.org/www-project-threat-dragon/) com
estes elementos: **atores** Operador e Atacante; **processos** Bot,
Pipeline (fila/cache), LSTM/MLflow, Estratégia; **stores** `.env`,
`mlruns/`, SQLite, `bot.log`; **entidades externas** Binance API e
Telegram; **fluxos** 1–6 do §3; e as ameaças STRIDE do §4 como ameaças
anexadas a cada elemento (S1/I1 no `.env`, T1/A4 no MLflow, E1 na
Binance, D1/D2 no Bot). O arquivo deste documento é a fonte da verdade;
o diagrama é só visualização.

## 9. Camadas adicionais — 2026-12-06

- **pip-audit bloqueante no CI** (qualquer vuln conhecida no
  `requirements.txt`; o pip-audit não tem filtro por severidade).
- **CodeQL security-extended** (além do Semgrep).
- **Dependabot docker** (imagem base fixada por digest).
- **Dependency review** em PRs (falha em HIGH/CRITICAL) e **OSSF
  Scorecard** semanal (`.github/workflows/`).
- **`/metrics` só em localhost** (`metrics.py`: `addr="127.0.0.1"`;
  antes o `prometheus_client` escutava em `0.0.0.0` por padrão).
- **Timeout CCXT explícito de 10 s** (`exchange_connector.py`,
  `data_handler.py`) com `enableRateLimit: True`.
- **Rate limiting de API / CORS / headers HTTP**: não se aplicam —
  o bot não expõe servidor HTTP público (só o `/metrics` local,
  desabilitado por padrão) nem API cross-origin.

## 10. Pente fino final — 2026-12-06

Verificação contra a baseline v2.1 completa (A1–A28 + B1–B13
pertinentes + §3) e correções aplicadas:

- **Reconciliação de ordens antes de enviar (A22)**:
  `exchange_connector.fetch_open_orders` + `bot_trading.
  _ordem_aberta_existente` — antes de enviar uma compra ou venda
  real (não-DRY_RUN), o bot verifica se já existe uma ordem aberta
  do mesmo par e lado e a adota em vez de duplicar (o envio anterior
  pode ter falhado por rede depois de aceito). **Atualizado
  14/12/2026 (auditoria quíntupla):** posição e intenções de ordem
  persistem no SQLite do pipeline, separadas por modo
  (dry_run/testnet/mainnet); a reconciliação roda na inicialização
  (pendente consultada por clientOrderId/id, aberta retomada,
  órfã adotada) e é **fail-closed** — `fetch_open_orders` levanta
  `ExchangeQueryError` em erro (nunca lista vazia) e nenhuma ordem
  sai no ciclo. Toda ordem leva `newClientOrderId` determinístico
  por ciclo/sinal, com a intenção gravada antes do envio e
  consultada antes de qualquer reenvio. Testes com falha injetada
  e restart simulado em `tests/test_position_store.py` e
  `tests/test_exchange_connector.py` (mocks, sem rede).
- **Permissões mínimas do CI (A23)**: `security-events: write` só
  no job `codeql`; demais jobs com `contents: read` (e o
  `scorecard.yml` com as quatro permissões no job `analysis`).
  O top-level fica vazio (`permissions: {}` — deny-by-default):
  sem ele o Scorecard pontuava 8 ("no topLevel permission
  defined"); com ele, 10.
  O upload-sarif do Scorecard subiu de CodeQL Action v3 para v4.
- **Secret scanning (A5)**: padrões de provedor + push protection
  ativos; padrões não-provedor e validity checks NÃO puderam ser
  ligados pela API (o PATCH retorna 200 mas não aplica — é ajuste
  de interface, em Settings → Code security, 1 min por repo).
- **Scorecard (A18)**: após o re-disparo, restam por desenho
  `Fuzzing` (sem infra de fuzzing), `CIIBestPractices` (cadastro
  manual), `CodeReview` (conflita com a branch protection
  só-status-checks, decisão 6) e `PinnedDependencies/pipCommand`
  (hash-pinning de pip — fora do escopo da baseline, que cobre
  Actions). O `SecurityPolicyID` (nota 4: o `SECURITY.md` existia
  mas não trazia link para o canal de reporte) foi corrigido com
  o link direto para os advisories — o re-disparo deve zerar o
  alerta.
- **Semgrep (A19)**: é portão de CI sem upload de SARIF; a
  evidência SARIF vem do CodeQL security-extended.
- **Backup (B12)**: o `mlflow.db`, o `mlruns/` e o
  `pipeline.sqlite3` são estado local do bot — faça backup com o
  bot parado (cópia dos arquivos) e restaure copiando de volta;
  se o estado se perder, o caminho de volta é retreinar
  (`train.py`) e deixar a fila/caches se reconstruírem sozinhos.
- **Monitoramento (A28)**: alerta no Telegram após 5 erros
  consecutivos + gauge de último ciclo no `/metrics` local
  (quando habilitado). Não há APM nem uptime externo.

## 11. Correção da auditoria de baseline v2.3 — 2026-12-07

- **A32 (Python 3.11 → 3.12)**: `python-version: "3.12"` no CI;
  Dockerfile nas duas etapas para
  `python:3.12.16-slim-bookworm@sha256:44cf1793...` (3.12.16 é o
  último patch da série, EOL 2028-10-31) e `python3.11` → `python3.12`
  nos caminhos de remoção. O `pip`/`setuptools`/`wheel` do build
  passam a ser fixados por versão exata.
- **PinnedDependencies / pip sem hash**: `requirements.txt`
  continua sendo a entrada curada (versionada com `==`), mas a
  instalação passa a usar `requirements.lock` (gerado por
  `pip-compile --generate-hashes`, 124 pacotes) com
  `pip install --require-hashes`. As ferramentas de CI (`bandit`,
  `pip-audit`, `pytest`) passam a ser instaladas de
  `requirements-ci.txt`, também com hashes. O lockfile é
  regenerado quando o `requirements.txt` muda (comando no cabeçalho
  do arquivo).
- **Semgrep (action arquivada)**: o job migrou de
  `semgrep/semgrep-action@713efdd...` (repositório arquivado) para
  o container oficial `semgrep/semgrep@sha256:0c8dfa7a...`
  (`semgrep scan --config auto --error`), mesmo padrão do facial.
- **A34 (`actions.lock`)**: `.github/workflows/actions.lock` gerado
  + job `lockfile` no CI (`gh actions-lock --verify`, bloqueante).
- **A21 (teste adversário)**: `docs/TESTE-ADVERSARIO.md` + testes
  executáveis em `tests/test_adversario.py` (22 testes). Quatro
  vetores encontraram falha real e foram corrigidos antes do push:
  `get_signal` com `+inf` retornava BUY; `stop_loss`/`take_profit`
  aceitavam NaN/inf em silêncio; `calculate_quantity` com NaN/inf
  levantava erro críptico; `validate_order` com NaN retornava
  `True` (ver `docs/TESTE-ADVERSARIO.md`).
- **A26 (plano de incidente)**: `docs/INCIDENT-RESPONSE.md`.
- **A25 (SBOM)**: já existia (Trivy, imagem CycloneDX) — mantido.
- **THREAT-MODEL.md**: este documento passa a ser o canônico
  (antes era `docs/threat-model.md`, minúsculo — a auditoria não o
  encontrou pelo nome). O arquivo minúsculo foi removido para não
  haver duas fontes que divergem.
- **zizmor (A34)**: `artipacked` (9 ocorrências — checkouts sem
  `persist-credentials: false`) corrigido; `archived-uses`
  (semgrep-action) corrigido pela migração acima. Após as
  correções, nova execução: 0 achados.
- **Acompanhamento 2026-12-07 (mesmo dia)**: o primeiro push deixou o
  CI vermelho em 2 jobs — `test` (o pip recusa instalar
  `requirements.lock` + `requirements-ci.txt` num só comando, pois
  fixam versões diferentes de pacotes compartilhados —
  `ResolutionImpossible`) e `semgrep` (3 achados
  `dependabot-missing-cooldown`, um por ecossistema). Correções:
  instalação dividida em dois comandos `pip install --require-hashes`
  e `cooldown: default-days: 7` em cada ecossistema do
  `dependabot.yml`. Links internos que apontavam para o antigo
  `docs/threat-model.md` foram atualizados para `docs/THREAT-MODEL.md`.

