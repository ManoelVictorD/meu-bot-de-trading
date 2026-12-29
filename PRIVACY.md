# Privacidade — Advanced Crypto Predictor: LSTM-Based Trading Bot

- **Telemetria de terceiros: nenhuma.** Sem analytics, pixel ou fonte
  externa rastreável na demonstração.
- **Dado local fica local.** O que a interface guarda no navegador
  (localStorage/IndexedDB, quando usa) serve só ao funcionamento no
  próprio dispositivo, com expiração e caminho de apagar/exportar na
  própria interface quando há dado do usuário.
- **Minimização:** só o campo necessário à tarefa; nada de CPF, senha
  ou dado sensível em log, URL ou armazenamento em claro.
- **Base legal e finalidade:** execução da tarefa pedida pelo usuário;
  nenhum compartilhamento com terceiros além do serviço que o próprio
  usuário configurar explicitamente.
- **Direitos:** apagar os dados locais do navegador encerra o
  tratamento local; dúvidas pelo canal do SECURITY.md.

## Retenção do registro de ordens e impacto (29/12/2026)

O bot guarda no SQLite do próprio operador a posição aberta e a
intenção de cada ordem, porque a retomada após queda precisa consultar
a exchange pelo `client_order_id` em vez de reenviar. Prazo por
finalidade: a posição vive enquanto estiver aberta e é limpa no
encerramento; a intenção vive enquanto não estiver resolvida e, depois
de resolvida, só serve de prova local da operação, cabendo ao operador
apagar o arquivo do banco quando encerrar o uso, o que elimina também
as cópias que ele mesmo tiver feito desse arquivo no ciclo de backup
dele. Nenhuma conservação posterior é feita pelo programa além disso,
e nenhuma hipótese do artigo 16 é invocada para reter dado de outra
pessoa, porque o registro é da operação do próprio operador, sem
conta de terceiro. Impacto, nos termos dos artigos 5, XVII, e 38: as
chaves da exchange ficam no ambiente do operador e nunca no banco de
posições; o risco alto seria vazar credencial ou duplicar ordem, e as
mitigações são a intenção gravada antes do envio, a reconciliação que
fecha sem enviar em dúvida e a ausência de telemetria. Sem tratamento
de dado pessoal de terceiro, não há operação de alto risco a relatar
à autoridade; se o bot passar a operar para terceiros, este registro
precisa ser refeito antes.
