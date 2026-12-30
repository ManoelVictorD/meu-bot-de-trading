"""Bot de trading BTC/USDT na Binance com previsão LSTM.

Fluxo a cada ciclo:
1. Ingestão: busca os candles recentes via cache-aside (``pipeline``) e
   enfileira o snapshot na fila de ingestão (SQLite).
2. Inferência: consome o snapshot mais recente da fila, calcula os
   indicadores e prepara a janela de 90 candles x 3 features
   [close, atr, ema_20] e prevê o preço do próximo candle com o modelo
   LSTM (carregado do registro do MLflow — ver ``model_registry``).
3. Gera o sinal (compra/venda/espera) com filtro de tendência (EMA 20).
4. Sem posição e sinal BUY: dimensiona a posição pelo risco, envia a ordem
   limite e só abre a posição após confirmar o preenchimento (fill).
5. Com posição aberta: verifica stop loss (1,5%), take profit (3,0%) e o
   sinal SELL — qualquer um deles encerra a posição com ordem de venda.

Segurança operacional:
- Por padrão o bot roda em DRY_RUN (nenhuma ordem real é enviada) e na
  TESTNET da Binance. Dinheiro real exige DRY_RUN=false E
  BINANCE_TESTNET=false, de forma explícita no .env.
- Posição e intenções de ordem são PERSISTIDAS no SQLite do pipeline
  (``position_store``), separadas por modo (dry_run/testnet/mainnet):
  restart retoma a posição (stop/take) e reconcilia com a exchange
  antes de enviar qualquer ordem. Reconciliação é fail-closed: erro
  de consulta = nenhuma ordem neste ciclo. Toda ordem leva
  ``newClientOrderId`` determinístico por ciclo/sinal, registrado
  antes do envio e consultado antes de qualquer reenvio.
- O loop nunca morre por erro transitório: exceções são registradas e o
  ciclo seguinte tenta novamente. Erros de ordem geram alerta no Telegram.
- Desligamento limpo (Ctrl+C / SIGTERM): ordens pendentes são canceladas.
"""

from __future__ import annotations

import logging
import signal
import threading
import time
from dataclasses import dataclass
from typing import Optional

import metrics
from data_handler import (
    inverse_transform_price,
    ohlcv_to_dataframe,
    prepare_input_data,
    validar_previsao,
)
from exchange_connector import (
    cancel_order,
    execute_limit_order,
    fetch_open_orders,
    fetch_order_by_client_id,
    fetch_order_by_id,
    fetch_order_status,
    get_binance_conn,
    get_market_limits,
    get_usdt_brl_rate,
)
from model_registry import load_model, resolve_model_source
from pipeline import (
    CandleCache,
    IngestionQueue,
    cache_key,
    connect_pipeline_db,
    snapshot_payload,
)
from position_store import (
    ReconciliationError,
    ensure_schema as ensure_position_schema,
    load_position,
    reconcile_startup,
    save_position,
    submit_order_idempotent,
    update_order_intent,
)
from strategy import calculate_quantity, check_exit, get_signal
from telegram_notifier import TelegramNotifier
from time_utils import now_ms
from utils import (
    get_env_bool,
    get_env_float,
    get_env_int,
    get_env_str,
    setup_logging,
)

# ---------------------------------------------------------------------------
# Configuração (tudo pode ser ajustado no .env — ver .env.example)
# ---------------------------------------------------------------------------
SYMBOL = get_env_str("SYMBOL", "BTC/USDT")
TIMEFRAME = get_env_str("TIMEFRAME", "15m")
FEATURE_LOOKBACK = get_env_int("FEATURE_LOOKBACK", 90)
EMA_PERIOD = get_env_int("EMA_PERIOD", 20)
VOLATILITY_LOOKBACK = get_env_int("VOLATILITY_LOOKBACK", 20)
# Origem do modelo (MODEL_URI > MODEL_FILE existente > registro do MLflow,
# models:/lstm-btc-usdt@champion): resolvida dentro de run(), depois que o
# logging está configurado — ver model_registry.resolve_model_source.
# MODEL_FILE é legado (o .h5 não é mais versionado); só tem efeito se o
# arquivo existir no disco.
# Fila + cache-aside (pipeline): SQLite local, estado — nunca commitado.
PIPELINE_DB_PATH = get_env_str("PIPELINE_DB_PATH", "pipeline.sqlite3")
CANDLE_CACHE_TTL_SECONDS = get_env_int("CANDLE_CACHE_TTL_SECONDS", 90)
# Métricas Prometheus (/metrics): DESABILITADAS por padrão — o bot não
# muda de comportamento sem METRICS_ENABLED=true (ver metrics.py).
# Quando habilitadas, sobem em http://localhost:METRICS_PORT/metrics.
METRICS_ENABLED = get_env_bool("METRICS_ENABLED", False)
METRICS_PORT = get_env_int("METRICS_PORT", 8001)
TRADING_CAPITAL_BRL = get_env_float("TRADING_CAPITAL_BRL", 100.0)
RISK_PER_TRADE = get_env_float("RISK_PER_TRADE", 0.01)
STOP_LOSS_PCT = get_env_float("STOP_LOSS_PCT", 0.015)
TAKE_PROFIT_PCT = get_env_float("TAKE_PROFIT_PCT", 0.03)
POLL_INTERVAL_SECONDS = get_env_int("POLL_INTERVAL_SECONDS", 60)
DRY_RUN = get_env_bool("DRY_RUN", True)
FILL_CHECK_WAIT_SECONDS = get_env_int("FILL_CHECK_WAIT_SECONDS", 5)

logger = logging.getLogger("trading_bot")
_stop_event = threading.Event()


def _request_stop(signum: int, frame: object) -> None:
    logger.info("Sinal de parada recebido (%s). Encerrando com segurança...", signum)
    _stop_event.set()


@dataclass
class Position:
    """Posição aberta (ou ordem pendente de abertura/fechamento)."""

    entry_price: float = 0.0
    quantity: float = 0.0
    order_id: Optional[str] = None
    # newClientOrderId determinístico da ordem pendente (idempotência).
    client_order_id: Optional[str] = None
    # "pending_buy" | "open" | "pending_sell" | None
    state: Optional[str] = None

    def to_dict(self) -> Optional[dict]:
        if self.state is None:
            return None
        return {
            "state": self.state,
            "entry_price": self.entry_price,
            "quantity": self.quantity,
            "order_id": self.order_id,
            "client_order_id": self.client_order_id,
        }

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "Position":
        if not data:
            return cls()
        return cls(
            entry_price=float(data["entry_price"]),
            quantity=float(data["quantity"]),
            order_id=data.get("order_id"),
            client_order_id=data.get("client_order_id"),
            state=data.get("state"),
        )

    @property
    def is_open(self) -> bool:
        return self.state == "open"

    @property
    def has_pending_order(self) -> bool:
        return self.state in ("pending_buy", "pending_sell")


def _order_fill_price(exchange, order_id: str, symbol: str) -> Optional[float]:
    """Preço médio de execução de uma ordem, ou None se indisponível."""
    try:
        order = exchange.fetch_order(order_id, symbol)
        average = order.get("average") or order.get("price")
        return float(average) if average else None
    except Exception as exc:  # noqa: BLE001 - apenas leitura de status
        logger.warning("Não foi possível ler o preço da ordem %s: %s", order_id, exc)
        return None


def _ordem_aberta_existente(exchange, symbol: str, side: str) -> Optional[dict]:
    """Devolve a primeira ordem aberta do par e lado, se houver.

    Reconciliação antes de enviar: se uma ordem nossa já está aberta
    na exchange — o envio anterior pode ter falhado por rede DEPOIS de
    aceito — ela é adotada em vez de enviar uma duplicada. Se a
    consulta falhar, ``fetch_open_orders`` levanta
    ``ExchangeQueryError`` e a exceção PROPAGA (fail-closed, auditoria
    14/12): erro nunca é tratado como "nenhuma ordem aberta".
    """
    for ordem in fetch_open_orders(exchange, symbol):
        if str(ordem.get("side", "")).lower() == side:
            return ordem
    return None


def _warn_thin_margin(exchange, quantity: float, current_price: float) -> None:
    """Aviso destacado quando o custo da ordem fica abaixo de 1,2× o valor
    mínimo do par. Não bloqueia a operação — apenas alerta que a margem é
    fina e que uma desvalorização do real pode passar a rejeitar as compras.
    Silencioso se os limites não puderem ser carregados (a validação em
    ``validate_order`` já registra esse caso como erro)."""
    try:
        min_cost = get_market_limits(exchange, SYMBOL).get("min_cost")
    except Exception as exc:  # noqa: BLE001 - o aviso nunca pode quebrar o ciclo
        logger.warning("Não foi possível verificar a margem sobre o mínimo: %s", exc)
        return
    if min_cost is None:
        return
    order_cost = quantity * current_price
    if order_cost < 1.2 * float(min_cost):
        logger.warning(
            "ATENÇÃO — custo da ordem $%.2f está abaixo de 1,2× o valor mínimo "
            "do par %s ($%.2f). Com capital de R$ %.2f, se o USDT/BRL subir "
            "(acima de ~6,67) ou o capital cair (abaixo de ~R$ 83), TODAS as "
            "compras serão rejeitadas. Considere aumentar "
            "TRADING_CAPITAL_BRL para R$ 150–200 (ver README).",
            order_cost,
            SYMBOL,
            float(min_cost),
            TRADING_CAPITAL_BRL,
        )


def _operation_mode() -> str:
    """Modo que separa o estado persistido: dry_run | testnet | mainnet."""
    if DRY_RUN:
        return "dry_run"
    return "testnet" if get_env_bool("BINANCE_TESTNET", True) else "mainnet"


def _validate_config() -> None:
    if TRADING_CAPITAL_BRL <= 0:
        raise ValueError("TRADING_CAPITAL_BRL deve ser > 0.")
    if not 0 < RISK_PER_TRADE < 1:
        raise ValueError("RISK_PER_TRADE deve estar entre 0 e 1 (ex.: 0.01).")
    if not 0 < STOP_LOSS_PCT < 1:
        raise ValueError("STOP_LOSS_PCT deve estar entre 0 e 1 (ex.: 0.015).")
    if not 0 < TAKE_PROFIT_PCT < 1:
        raise ValueError("TAKE_PROFIT_PCT deve estar entre 0 e 1 (ex.: 0.03).")
    if POLL_INTERVAL_SECONDS < 5:
        raise ValueError("POLL_INTERVAL_SECONDS deve ser >= 5.")


def run() -> None:
    """Loop principal do bot. Roda até receber SIGINT/SIGTERM."""
    _validate_config()
    setup_logging(get_env_str("LOG_LEVEL", "INFO"))

    if DRY_RUN:
        logger.info("DRY_RUN ativado: nenhuma ordem real será enviada.")
    if METRICS_ENABLED:
        metrics.start_metrics_server(METRICS_PORT)
        metrics.set_dry_run(DRY_RUN)
    logger.info(
        "Bot iniciado | %s %s | capital R$ %.2f | risco %.2f%% | stop %.2f%% | alvo %.2f%%",
        SYMBOL,
        TIMEFRAME,
        TRADING_CAPITAL_BRL,
        RISK_PER_TRADE * 100,
        STOP_LOSS_PCT * 100,
        TAKE_PROFIT_PCT * 100,
    )

    notifier = TelegramNotifier()
    exchange = get_binance_conn(require_keys=not DRY_RUN)
    model = load_model(resolve_model_source())

    # Fila + cache-aside (pipeline.py): uma só conexão SQLite para os dois.
    # A posição/intenções (position_store) vivem no MESMO SQLite.
    pipeline_conn = connect_pipeline_db(PIPELINE_DB_PATH)
    candle_cache = CandleCache(pipeline_conn)
    ingestion_queue = IngestionQueue(pipeline_conn)

    mode = _operation_mode()
    ensure_position_schema(pipeline_conn)
    # Restart retoma a posição persistida (stop/take) do MESMO modo —
    # posição simulada nunca vira dinheiro real nem o contrário.
    # Estado corrompido levanta PositionStoreError e o bot não sobe
    # (fail-closed: nunca descartar posição em silêncio).
    position = Position.from_dict(load_position(pipeline_conn, SYMBOL, mode))
    if position.state is not None:
        logger.warning(
            "Posição persistida retomada (%s): estado=%s qty=%.6f entrada=$%.2f.",
            mode, position.state, position.quantity, position.entry_price,
        )
    # Fora do DRY_RUN, nenhuma ordem sai antes de reconciliar com a
    # exchange (fail-closed); a reconciliação é tentada a cada ciclo
    # até passar. Em DRY_RUN não há ordem na exchange para reconciliar.
    reconciled = DRY_RUN
    consecutive_errors = 0

    def persist_position() -> None:
        save_position(pipeline_conn, SYMBOL, mode, position.to_dict())

    def set_position(new_position: Position) -> None:
        nonlocal position
        position = new_position
        persist_position()

    try:
        signal.signal(signal.SIGINT, _request_stop)
        signal.signal(signal.SIGTERM, _request_stop)
    except ValueError:
        # signal.signal só funciona na thread principal. Se run() for chamado
        # de outra thread, o bot ainda inicia — só não responde a SIGINT /
        # SIGTERM; a parada passa a depender de _stop_event.
        logger.warning(
            "run() não está na thread principal: handlers de SIGINT/SIGTERM "
            "não registrados; use _stop_event para encerrar o bot."
        )

    while not _stop_event.is_set():
        cycle_start = time.monotonic()
        try:
            # 0. Reconciliação de inicialização (fail-closed) ------------
            # Erro de consulta = nenhuma ordem neste ciclo e nenhuma
            # posição nova; tenta de novo no próximo ciclo.
            if not reconciled:
                try:
                    reconciled_position = reconcile_startup(
                        pipeline_conn,
                        symbol=SYMBOL,
                        mode=mode,
                        position=position.to_dict(),
                        fetch_open_orders_fn=lambda: fetch_open_orders(
                            exchange, SYMBOL
                        ),
                        fetch_by_client_id_fn=lambda cid: (
                            fetch_order_by_client_id(exchange, cid, SYMBOL)
                        ),
                        fetch_by_id_fn=lambda oid: fetch_order_by_id(
                            exchange, oid, SYMBOL
                        ),
                    )
                except ReconciliationError as exc:
                    logger.error(
                        "Reconciliação inicial falhou (fail-closed, "
                        "nenhuma ordem neste ciclo): %s", exc,
                    )
                    notifier.error(
                        "Reconciliação com a exchange falhou; nenhuma "
                        f"ordem será enviada até reconciliar. {exc}"
                    )
                    _stop_event.wait(POLL_INTERVAL_SECONDS)
                    continue
                position = Position.from_dict(reconciled_position)
                reconciled = True
                logger.info(
                    "Reconciliação inicial OK | posição: %s",
                    position.state or "sem posição",
                )

            # 1. Câmbio e dados -------------------------------------------
            # Ingestão desacoplada da inferência (pipeline.py): a ingestão
            # busca os candles (com cache-aside por TTL) e enfileira o
            # snapshot; a inferência consome o snapshot mais recente da
            # fila. Se a ingestão falhar, o ciclo tenta de novo — a fila
            # guarda o último snapshot para a próxima execução.
            brl_rate = get_usdt_brl_rate(exchange)
            if brl_rate is None:
                logger.warning("Falha ao obter taxa USDT/BRL. Tentando no próximo ciclo.")
                _stop_event.wait(POLL_INTERVAL_SECONDS)
                continue
            capital_usd = TRADING_CAPITAL_BRL / brl_rate

            ohlcv_limit = FEATURE_LOOKBACK + EMA_PERIOD + 50
            ohlcv = candle_cache.get_or_fetch(
                cache_key(SYMBOL, TIMEFRAME, ohlcv_limit),
                lambda: exchange.fetch_ohlcv(
                    SYMBOL, timeframe=TIMEFRAME, limit=ohlcv_limit
                ),
                CANDLE_CACHE_TTL_SECONDS,
            )
            if not ohlcv:
                logger.warning("Falha ao obter candles. Tentando no próximo ciclo.")
                _stop_event.wait(POLL_INTERVAL_SECONDS)
                continue
            ingestion_queue.enqueue(
                snapshot_payload(SYMBOL, TIMEFRAME, ohlcv, now_ms())
            )
            snapshot = ingestion_queue.pop_latest()
            if snapshot is None:  # defensivo: acabamos de enfileirar
                logger.warning("Fila de ingestão vazia após enqueue. Tentando no próximo ciclo.")
                _stop_event.wait(POLL_INTERVAL_SECONDS)
                continue
            df = ohlcv_to_dataframe(
                snapshot["ohlcv"],
                FEATURE_LOOKBACK,
                EMA_PERIOD,
                VOLATILITY_LOOKBACK,
            )
            if df is None or df.empty:
                logger.warning("Falha ao obter dados históricos. Tentando no próximo ciclo.")
                _stop_event.wait(POLL_INTERVAL_SECONDS)
                continue

            x_input, scaler = prepare_input_data(df, FEATURE_LOOKBACK)
            # Identidade do ciclo/sinal p/ o newClientOrderId
            # determinístico: o timestamp do último candle. Repetir o
            # mesmo ciclo gera o mesmo id (idempotência).
            try:
                cycle_key = str(int(snapshot["ohlcv"][-1][0]))
            except (KeyError, IndexError, TypeError, ValueError):
                cycle_key = str(now_ms())
            current_price = float(df["close"].iloc[-1])
            ema_recent = float(df["ema_20"].iloc[-1])

            # 2. Previsão --------------------------------------------------
            pred_scaled = model.predict(x_input, verbose=0)
            target_price = inverse_transform_price(scaler, validar_previsao(pred_scaled))

            # 3. Sinal -----------------------------------------------------
            signal_value = get_signal(target_price, current_price, ema_recent)
            logger.info(
                "BTC atual: $%.2f | Previsto: $%.2f | EMA 20: $%.2f | Sinal: %s | Posição: %s",
                current_price,
                target_price,
                ema_recent,
                signal_value,
                position.state or "sem posição",
            )
            # Métricas (no-op quando /metrics está desabilitado).
            metrics.set_market(current_price, target_price, signal_value)
            metrics.set_position(position.is_open)
            metrics.set_pipeline(
                ingestion_queue.pending_count(),
                candle_cache.hits,
                candle_cache.misses,
            )

            # 4a. Acompanhar ordem pendente (compra ou venda) --------------
            if position.has_pending_order:
                # Pendente sem order_id = envio ambíguo (a exchange pode
                # ter aceitado): consulta pelo clientOrderId antes de
                # qualquer outra coisa; erro mantém pendente (fail-closed).
                if not position.order_id and position.client_order_id:
                    try:
                        found: object = fetch_order_by_client_id(
                            exchange, position.client_order_id, SYMBOL
                        )
                    except Exception as exc:  # noqa: BLE001 - fail-closed
                        logger.error(
                            "Consulta da ordem pendente falhou (%s); "
                            "mantendo pendente sem enviar nada.", exc,
                        )
                        found = "unknown"
                    if found is None:
                        # Inexistência definitiva: nunca chegou lá.
                        update_order_intent(
                            pipeline_conn, position.client_order_id,
                            status="not_sent",
                        )
                        if position.state == "pending_sell":
                            position.state = "open"
                            position.client_order_id = None
                            persist_position()
                        else:
                            set_position(Position())
                    elif isinstance(found, dict):
                        position.order_id = (
                            str(found.get("id")) if found.get("id") else None
                        )
                        persist_position()
                if position.has_pending_order and position.order_id:
                    status = fetch_order_status(exchange, position.order_id, SYMBOL)
                    if status == "closed":
                        fill_price = _order_fill_price(exchange, position.order_id, SYMBOL) or current_price
                        if position.client_order_id:
                            update_order_intent(
                                pipeline_conn, position.client_order_id,
                                status="closed", order_id=position.order_id,
                            )
                        if position.state == "pending_buy":
                            position.entry_price = fill_price
                            position.state = "open"
                            position.order_id = None
                            position.client_order_id = None
                            persist_position()
                            logger.info("Compra preenchida a $%.2f. Posição aberta.", fill_price)
                            notifier.trade_opened("BUY", SYMBOL, position.quantity, fill_price)
                        else:  # pending_sell
                            pnl_pct = (fill_price / position.entry_price - 1) * 100
                            logger.info("Venda preenchida a $%.2f (%+.2f%%). Posição encerrada.", fill_price, pnl_pct)
                            notifier.trade_closed("saída executada", SYMBOL, position.quantity, fill_price, pnl_pct)
                            set_position(Position())
                    elif status in ("canceled", "expired", "rejected"):
                        logger.warning("Ordem %s %s — descartando.", position.order_id, status)
                        if position.client_order_id:
                            update_order_intent(
                                pipeline_conn, position.client_order_id,
                                status=status, order_id=position.order_id,
                            )
                        if position.state == "pending_sell":
                            # A venda falhou: a posição continua aberta.
                            position.state = "open"
                            position.order_id = None
                            position.client_order_id = None
                            persist_position()
                        else:
                            set_position(Position())
                    # status "open"/None (desconhecido): aguarda o próximo
                    # ciclo sem enviar nada (fail-closed).

            # 4b. Abertura de posição --------------------------------------
            elif position.state is None and signal_value == "BUY":
                quantity = calculate_quantity(
                    capital_usd, RISK_PER_TRADE, current_price, STOP_LOSS_PCT,
                    exchange=exchange, symbol=SYMBOL,
                )
                if quantity > 0:
                    _warn_thin_margin(exchange, quantity, current_price)
                if quantity <= 0:
                    logger.warning(
                        "Quantidade calculada é zero — capital/risco insuficientes "
                        "para o mínimo do par. Verifique TRADING_CAPITAL_BRL."
                    )
                elif DRY_RUN:
                    logger.info(
                        "[DRY RUN] Compra simulada: %.6f %s a $%.2f (sem envio real).",
                        quantity, SYMBOL, current_price,
                    )
                    set_position(Position(
                        entry_price=current_price, quantity=quantity, state="open"
                    ))
                    notifier.trade_opened("BUY (simulado)", SYMBOL, quantity, current_price)
                else:
                    # Envio idempotente fail-closed: reconcilia intenções
                    # e ordens abertas antes; intenção + posição pendente
                    # persistidas ANTES de enviar; newClientOrderId
                    # determinístico do ciclo.
                    result = submit_order_idempotent(
                        pipeline_conn,
                        symbol=SYMBOL, mode=mode, side="buy",
                        quantity=quantity, price=current_price,
                        cycle_key=cycle_key,
                        fetch_open_orders_fn=lambda: fetch_open_orders(
                            exchange, SYMBOL
                        ),
                        fetch_by_client_id_fn=lambda cid: (
                            fetch_order_by_client_id(exchange, cid, SYMBOL)
                        ),
                        execute_fn=lambda cid: execute_limit_order(
                            exchange, SYMBOL, "buy", quantity, current_price,
                            client_order_id=cid,
                        ),
                        before_send_fn=lambda cid: set_position(Position(
                            entry_price=current_price, quantity=quantity,
                            client_order_id=cid, state="pending_buy",
                        )),
                    )
                    order = result["order"]
                    if result["action"] == "blocked":
                        # Nada foi (re)enviado neste ciclo. Se houve
                        # intenção registrada, a posição pendente já está
                        # persistida e o próximo ciclo reconcilia pelo
                        # clientOrderId antes de qualquer reenvio.
                        logger.error(
                            "Compra bloqueada (fail-closed): %s",
                            result["reason"],
                        )
                        notifier.error(
                            f"Compra {SYMBOL} não enviada (reconciliação): "
                            f"{result['reason']}"
                        )
                        if result["client_order_id"] and position.state is None:
                            set_position(Position(
                                entry_price=current_price, quantity=quantity,
                                client_order_id=result["client_order_id"],
                                state="pending_buy",
                            ))
                    elif result["action"] == "adopted_closed":
                        fill_price = float(
                            order.get("average") or order.get("price")
                            or current_price
                        )
                        set_position(Position(
                            entry_price=fill_price,
                            quantity=float(
                                order.get("filled") or order.get("amount")
                                or quantity
                            ),
                            state="open",
                        ))
                        logger.warning(
                            "Compra anterior já preenchida (id=%s): posição "
                            "adotada sem enviar outra.", order.get("id"),
                        )
                        notifier.trade_opened(
                            "BUY", SYMBOL, position.quantity, fill_price
                        )
                    else:  # sent | adopted_open
                        set_position(Position(
                            entry_price=float(order.get("price") or current_price),
                            quantity=float(order.get("amount") or quantity),
                            order_id=str(order.get("id")),
                            client_order_id=result["client_order_id"],
                            state="pending_buy",
                        ))
                        _stop_event.wait(FILL_CHECK_WAIT_SECONDS)

            # 4c. Encerramento de posição ----------------------------------
            elif position.is_open:
                exit_reason = check_exit(current_price, position.entry_price, STOP_LOSS_PCT, TAKE_PROFIT_PCT)
                should_sell = exit_reason is not None or signal_value == "SELL"
                reason = exit_reason or ("sinal SELL" if signal_value == "SELL" else "")
                if should_sell:
                    logger.info("Encerrando posição (%s) a $%.2f.", reason, current_price)
                    if DRY_RUN:
                        pnl_pct = (current_price / position.entry_price - 1) * 100
                        logger.info("[DRY RUN] Venda simulada (%s): %+.2f%%.", reason, pnl_pct)
                        notifier.trade_closed(reason + " (simulado)", SYMBOL, position.quantity, current_price, pnl_pct)
                        set_position(Position())
                    else:
                        sell_quantity = position.quantity
                        entry_price = position.entry_price

                        def _persist_pending_sell(cid: str) -> None:
                            position.state = "pending_sell"
                            position.client_order_id = cid
                            position.order_id = None
                            persist_position()

                        result = submit_order_idempotent(
                            pipeline_conn,
                            symbol=SYMBOL, mode=mode, side="sell",
                            quantity=sell_quantity, price=current_price,
                            cycle_key=cycle_key,
                            fetch_open_orders_fn=lambda: fetch_open_orders(
                                exchange, SYMBOL
                            ),
                            fetch_by_client_id_fn=lambda cid: (
                                fetch_order_by_client_id(exchange, cid, SYMBOL)
                            ),
                            execute_fn=lambda cid: execute_limit_order(
                                exchange, SYMBOL, "sell", sell_quantity,
                                current_price, client_order_id=cid,
                            ),
                            before_send_fn=_persist_pending_sell,
                        )
                        order = result["order"]
                        if result["action"] == "blocked":
                            logger.error(
                                "Venda bloqueada (fail-closed): %s",
                                result["reason"],
                            )
                            notifier.error(
                                f"Venda {SYMBOL} não enviada "
                                f"(reconciliação): {result['reason']}"
                            )
                            if result["client_order_id"] and position.is_open:
                                _persist_pending_sell(result["client_order_id"])
                        elif result["action"] == "adopted_closed":
                            fill_price = float(
                                order.get("average") or order.get("price")
                                or current_price
                            )
                            pnl_pct = (fill_price / entry_price - 1) * 100
                            logger.warning(
                                "Venda anterior já preenchida (id=%s): "
                                "posição encerrada sem enviar outra.",
                                order.get("id"),
                            )
                            notifier.trade_closed(
                                reason, SYMBOL, sell_quantity, fill_price, pnl_pct
                            )
                            set_position(Position())
                        else:  # sent | adopted_open
                            position.state = "pending_sell"
                            position.order_id = str(order.get("id"))
                            position.client_order_id = result["client_order_id"]
                            persist_position()
                            _stop_event.wait(FILL_CHECK_WAIT_SECONDS)

            consecutive_errors = 0
            metrics.record_cycle_ok(time.monotonic() - cycle_start)

        except Exception as exc:  # noqa: BLE001 - o loop não pode morrer por erro transitório
            consecutive_errors += 1
            metrics.record_cycle_error(time.monotonic() - cycle_start)
            logger.exception("Erro no ciclo #%d: %s", consecutive_errors, exc)
            if consecutive_errors >= 5:
                notifier.error(f"{consecutive_errors} erros consecutivos no loop. Último: {exc}")
                consecutive_errors = 0

        _stop_event.wait(POLL_INTERVAL_SECONDS)

    # Desligamento limpo: cancela ordem pendente, se houver. A posição
    # pendente CONTINUA persistida: no próximo start a reconciliação
    # confirma o cancelamento (ou o fill) antes de qualquer ordem nova.
    if position.has_pending_order and position.order_id and not DRY_RUN:
        logger.info("Cancelando ordem pendente %s antes de sair.", position.order_id)
        cancel_order(exchange, position.order_id, SYMBOL)
    pipeline_conn.close()
    logger.info("Bot encerrado.")


if __name__ == "__main__":
    run()
