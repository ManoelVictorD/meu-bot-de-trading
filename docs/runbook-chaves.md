# Runbook — Chaves da Binance e Kill-Switch

> Procedimentos operacionais para as chaves de API do bot. Leia isto
> ANTES de criar a primeira chave. O modelo de ameaça completo está em
> `docs/threat-model.md` (KC-1: chave vazada → abuso → drenagem).
>
> **Regras de ouro (não negociáveis):**
> 1. A chave NUNCA tem permissão de saque (**sem retirada**).
> 2. A chave SEMPRE tem whitelist de IP (só o IP da máquina do bot).
> 3. A chave NUNCA vai para o Git, para log, para imagem Docker ou para
>    mensagem — só em variável de ambiente (`.env`).
> 4. Dinheiro real exige `DRY_RUN=false` **E** `BINANCE_TESTNET=false`
>    explícitos — e nunca os dois ao mesmo tempo que um teste.

---

## 1. Criar a chave (primeira vez)

1. Binance → Perfil → **API Management** → **Create API**.
2. Tipo: **System generated** (a Binance gera o par chave/segredo).
3. Rótulo: `meu-bot-de-trading` (+ data, ex.: `meu-bot-de-trading-2026-12-05`).
4. **Permissões — marcar SOMENTE:**
   - [x] **Enable Spot & Margin Trading**
   - [ ] Enable Withdrawals — **NÃO MARCAR (sem retirada)**
   - [ ] Enable Futures — **NÃO MARCAR** (o bot só opera spot)
   - [ ] Enable Margin — **NÃO MARCAR** (o bot não usa margem)
5. **Restrição de IP — marcar e preencher:**
   - [x] **Restrict access to trusted IPs only**
   - Adicione o IP público fixo da máquina do bot. Descubra com:
     `curl -s https://ifconfig.me`
   - Sem IP fixo, prefira rodar o bot numa máquina com IP estável; se o
     IP mudar, a Binance rejeita as chamadas e o bot registra o erro —
     atualize a whitelist (passo 2) antes de concluir que "o bot quebrou".
6. Complete o 2FA da Binance e **copie o segredo na hora** (ele só é
   exibido uma vez).
7. No `.env` do bot (nunca em outro lugar):
   ```bash
   BINANCE_API_KEY=<chave>
   BINANCE_API_SECRET=<segredo>
   BINANCE_TESTNET=true
   DRY_RUN=true
   ```
8. **Verificação** (faça antes de qualquer operação):
   - Rode `python bot_trading.py` e confirme no log:
     `Conectado à Binance em modo TESTNET` e `DRY_RUN ativado`.
   - Na Binance, em API Management, confirme: **Withdrawals: off**,
     **IP Restriction: on**, **Spot & Margin Trading: on**.
   - Se qualquer item divergir, NÃO opere — corrija primeiro.

## 2. Rotação da chave (troca programada)

**Quando:** a cada **90 dias**, ou imediatamente após qualquer suspeita
de vazamento (ver §4). Rode com `DRY_RUN=true` durante a rotação.

1. Pare o bot (`Ctrl+C` — ordens pendentes são canceladas).
2. Binance → API Management → **Create API** com o mesmo procedimento
   do §1 (novo rótulo com a data nova). Não apague a chave antiga ainda.
3. Atualize o `.env` com a chave/segredo novos.
4. Rode o bot e confirme: conecta na testnet, `DRY_RUN ativado`, e um
   ciclo completo roda sem erro de autenticação.
5. **Só então** apague a chave antiga (API Management → Delete).
6. Registre no `CHANGELOG.md` (seção Unreleased): `Rotação de chave
   Binance em <data> — motivo: <programada|incidente>`.
7. Se a rotação foi por incidente, siga o §4 até o fim antes de operar.

> Nunca deixe duas chaves válidas por mais tempo que o necessário: a
> janela entre o passo 2 e o passo 5 é a única em que há duas chaves
> ativas — feche-a no mesmo dia.

## 3. Kill-switch (parar tudo, agora)

Use quando: ordem estranha na conta, alerta de erro repetido, suspeita de
vazamento, ou o bot se comporta de forma inesperada.

**Ordem de execução (do mais rápido ao definitivo):**

| # | Ação | Onde | Efeito |
|---|---|---|---|
| 1 | Pare o bot | Terminal: `Ctrl+C` (ou mate o processo) | Nenhuma ordem nova é enviada; ordem pendente é cancelada. |
| 2 | Trave o bot em simulação | `.env`: `DRY_RUN=true` | Mesmo que o bot seja reiniciado por engano, nada real é enviado. |
| 3 | Desative a chave | Binance → API Management → **Disable** (ou Delete) | A chave para de funcionar imediatamente, de qualquer IP. |
| 4 | Cancele ordens abertas | Binance → Spot → Open Orders → Cancel All | Nenhuma ordem fica pendente na exchange. |
| 5 | Verifique a conta | Binance → Order History + Wallet | Confirme que não há ordem ou saque desconhecido. |

Depois do kill-switch, **não religue o bot** até entender a causa. Se
houve ordem desconhecida, trate como incidente (§4).

## 4. Resposta a incidente — chave possivelmente vazada

Sinais: alerta do Telegram de ordem que você não reconhece; e-mail da
Binance sobre login/API de IP estranho; Gitleaks sinalizou o repositório;
você colou a chave num lugar errado.

1. **Kill-switch imediato** (§3, passos 1–5). Não investigue antes de
   travar: minutos importam.
2. **Revogue a chave** (Delete em API Management). Chave vazada é chave
   morta — não adianta "apagar o commit" ou "editar o log": o histórico
   do Git guarda o valor para sempre, e qualquer cópia dele também.
3. **Verifique a conta**: ordens, saques, histórico de login, e-mails da
   Binance. Se houver saque ou ordem desconhecida: abra um ticket no
   suporte da Binance com horários (UTC, em ms — ver `time_utils`) e
   registre o ocorrido.
4. **Descubra a origem do vazamento**: `git log -S <trecho da chave>`
   (pickaxe), `gitleaks detect --no-git` no diretório, revisão do
   `bot.log` (a redação deve ter mascarado — se não mascarou, é bug e
   precisa de correção antes de religar).
5. **Rode a rotação** (§2) com uma chave nova, do zero.
6. **Religue em DRY_RUN + testnet** e observe ao menos 5 ciclos antes de
   considerar operar.
7. **Registre**: anote data, origem (se descoberta) e ações no
   `CHANGELOG.md` e, se houver perda, no `SECURITY.md` (reporte privado
   via GitHub Security Advisories se o vazamento envolver o repositório).

## 5. Telegram — token do bot

- Criação: `@BotFather` → `/newbot` → token vai para
  `TELEGRAM_BOT_TOKEN` no `.env` (nunca no código).
- **Rotação:** `/revoke` no `@BotFather` gera um token novo e mata o
  antigo imediatamente; atualize o `.env` e reinicie o bot. Faça isso se
  o token vazar — o mesmo raciocínio do §4 vale aqui (o dano é menor:
  só permite enviar mensagens como o bot).
- O `TELEGRAM_CHAT_ID` não é segredo, mas também não precisa ser público.

## 6. Checklist rápido (antes de operar com dinheiro real)

- [ ] `DRY_RUN=false` e `BINANCE_TESTNET=false` foram uma decisão
      consciente, não um acidente (os padrões são `true`).
- [ ] Chave sem saque, com IP fixo, só Spot & Margin Trading (§1, passo 8).
- [ ] Bot rodou ao menos 1 dia em DRY_RUN + testnet sem erros.
- [ ] Kill-switch conhecido de cabeça (§3) e testado uma vez.
- [ ] Data da última rotação anotada (próxima em 90 dias).
- [ ] `bot.log` revisado: nenhum segredo visível, nenhum erro repetido.

## 7. O que NUNCA fazer

- Nunca criar a chave com saque "só para testar".
- Nunca desmarcar a whitelist de IP "só para facilitar".
- Nunca colar a chave em issue, PR, mensagem, print ou vídeo.
- Nunca commitar o `.env` — nem "só dessa vez", nem "depois eu removo".
- Nunca operar em mainnet sem ter rodado o mesmo modelo em DRY_RUN.
