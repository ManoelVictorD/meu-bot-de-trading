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
)
from exchange_connector import (
    cancel_order,
    execute_limit_order,
    fetch_open_orders,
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
    # "pending_buy" | "open" | "pending_sell" | None
    state: Optional[str] = None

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

    Reconciliação antes de enviar (A22, pente fino final 2026-12-06):
    se uma ordem nossa já está aberta na exchange — o envio anterior
    pode ter falhado por rede DEPOIS de aceito — ela é adotada em vez
    de enviar uma duplicada. Se a consulta falhar, ``fetch_open_orders``
    devolve [] e o fluxo segue como antes (sem reconciliar).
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
    pipeline_conn = connect_pipeline_db(PIPELINE_DB_PATH)
    candle_cache = CandleCache(pipeline_conn)
    ingestion_queue = IngestionQueue(pipeline_conn)

    position = Position()
    consecutive_errors = 0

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
            current_price = float(df["close"].iloc[-1])
            ema_recent = float(df["ema_20"].iloc[-1])

            # 2. Previsão --------------------------------------------------
            pred_scaled = model.predict(x_input, verbose=0)
            target_price = inverse_transform_price(scaler, float(pred_scaled[0, 0]))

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
            if position.has_pending_order and position.order_id:
                status = fetch_order_status(exchange, position.order_id, SYMBOL)
                if status == "closed":
                    fill_price = _order_fill_price(exchange, position.order_id, SYMBOL) or current_price
                    if position.state == "pending_buy":
                        position.entry_price = fill_price
                        position.state = "open"
                        logger.info("Compra preenchida a $%.2f. Posição aberta.", fill_price)
                        notifier.trade_opened("BUY", SYMBOL, position.quantity, fill_price)
                    else:  # pending_sell
                        pnl_pct = (fill_price / position.entry_price - 1) * 100
                        logger.info("Venda preenchida a $%.2f (%+.2f%%). Posição encerrada.", fill_price, pnl_pct)
                        notifier.trade_closed("saída executada", SYMBOL, position.quantity, fill_price, pnl_pct)
                        position = Position()
                elif status in ("canceled", "expired", "rejected"):
                    logger.warning("Ordem %s %s — descartando.", position.order_id, status)
                    if position.state == "pending_sell":
                        # A venda falhou: a posição continua aberta.
                        position.state = "open"
                        position.order_id = None
                    else:
                        position = Position()
                # Se ainda estiver "open", aguardamos o próximo ciclo.

            # 4b. Abertura de posição --------------------------------------
            elif position.state is None and signal_value == "BUY":
                quantity = calculate_quantity(
                    capital_usd, RISK_PER_TRADE, current_price, STOP_LOSS_PCT,
                    exchange=exchange, symbol=SYMBOL,
                )
                if quantity > 0:
                    # Margem sobre o valor mínimo da exchange: com o capital
                    # padrão (R$ 100) a ordem custa ~US$ 12,35, apenas ~20%
                    # acima do mínimo de US$ 10 do par. Aviso único e
                    # destacado quando o custo fica abaixo de 1,2× o mínimo —
                    # abaixo disso, qualquer desvalorização do real (ou queda
                    # de capital) passa a rejeitar todas as compras.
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
                    position = Position(
                        entry_price=current_price, quantity=quantity, state="open"
                    )
                    notifier.trade_opened("BUY (simulado)", SYMBOL, quantity, current_price)
                else:
                    # Reconciliação (A22): se uma compra nossa já está
                    # aberta na exchange, adota ela em vez de enviar
                    # uma duplicada (o envio anterior pode ter falhado
                    # por rede depois de aceito).
                    existente = _ordem_aberta_existente(exchange, SYMBOL, "buy")
                    if existente is not None:
                        logger.warning(
                            "Compra de %s já aberta na exchange (id=%s): "
                            "adotando em vez de enviar outra.",
                            SYMBOL,
                            existente.get("id"),
                        )
                        position = Position(
                            entry_price=float(
                                existente.get("price") or current_price
                            ),
                            quantity=float(
                                existente.get("amount") or quantity
                            ),
                            order_id=str(existente.get("id")),
                            state="pending_buy",
                        )
                        _stop_event.wait(FILL_CHECK_WAIT_SECONDS)
                    else:
                        order = execute_limit_order(exchange, SYMBOL, "buy", quantity, current_price)
                        if order is None:
                            notifier.error(f"Falha ao enviar ordem de compra {SYMBOL}.")
                        else:
                            position = Position(
                                entry_price=current_price,
                                quantity=quantity,
                                order_id=str(order.get("id")),
                                state="pending_buy",
                            )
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
                        position = Position()
                    else:
                        # Reconciliação (A22): se uma venda nossa já
                        # está aberta na exchange, adota ela em vez de
                        # enviar uma duplicada (mesmo caso da compra).
                        existente = _ordem_aberta_existente(exchange, SYMBOL, "sell")
                        if existente is not None:
                            logger.warning(
                                "Venda de %s já aberta na exchange (id=%s): "
                                "adotando em vez de enviar outra.",
                                SYMBOL,
                                existente.get("id"),
                            )
                            position.order_id = str(existente.get("id"))
                            position.state = "pending_sell"
                            _stop_event.wait(FILL_CHECK_WAIT_SECONDS)
                        else:
                            order = execute_limit_order(
                                exchange, SYMBOL, "sell", position.quantity, current_price
                            )
                            if order is None:
                                notifier.error(f"Falha ao enviar ordem de venda {SYMBOL} ({reason}).")
                            else:
                                position.order_id = str(order.get("id"))
                                position.state = "pending_sell"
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

    # Desligamento limpo: cancela ordem pendente, se houver.
    if position.has_pending_order and position.order_id:
        logger.info("Cancelando ordem pendente %s antes de sair.", position.order_id)
        cancel_order(exchange, position.order_id, SYMBOL)
    pipeline_conn.close()
    logger.info("Bot encerrado.")


if __name__ == "__main__":
    run()
