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
| A5 | Estado da posição (em memória) + logs (`bot.log`) | Médio. Logs podem vazar chaves se a redação falhar; a posição perdida no restart pode deixar ordem órfã. |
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
| T4 | Dependência comprometida (supply chain) | Versões fixadas em `requirements.txt`; Dependabot; Trivy no CI (imagem); Bandit/Semgrep/CodeQL no CI. | Médio — não há hash-pinning (`pip hash-checking`) nem SBOM publicado ainda. |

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
| RA-2 | Sem hash-pinning das dependências nem SBOM publicado | Versões fixadas + Dependabot + Trivy cobrem o essencial; hash-pinning é P2. |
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
