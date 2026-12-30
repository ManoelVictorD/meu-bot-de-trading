"""Persistência da posição/ordens + reconciliação fail-closed (auditoria 14/12).

Antes desta correção a posição vivia só em memória: um restart com a
posição preenchida perdia stop/take e podia abrir uma segunda posição, e
a reconciliação era fail-open (``fetch_open_orders`` devolvia ``[]`` em
erro de rede e o bot enviava uma ordem nova — justamente a duplicidade
que a reconciliação deveria evitar).

Desenho (só biblioteca padrão, mesmo SQLite do ``pipeline.py``):

- **Posição persistida** (``trading_position``, uma linha por
  ``symbol``+``mode``): estado, preço de entrada, quantidade, id da
  ordem e ``client_order_id``. ``mode`` separa ``dry_run``/``testnet``/
  ``mainnet`` — uma posição simulada nunca é retomada como dinheiro real
  (e vice-versa). Toda transição de estado é gravada na hora, antes de
  qualquer envio à exchange.
- **Intenção de ordem persistida antes do envio**
  (``trading_order_intents``): o ``newClientOrderId`` determinístico é
  registrado ANTES de enviar. Se o processo cair depois de a exchange
  aceitar a ordem e antes de registrar o id, a retomada consulta a
  exchange por esse id em vez de reenviar.
- **``newClientOrderId`` determinístico e idempotente** por
  modo/par/lado/ciclo (candle do sinal): repetir o mesmo ciclo gera o
  mesmo id; uma nova tentativa só ganha id novo depois que a anterior
  foi confirmada terminal sem preenchimento (cancelada/rejeitada/
  expirada/inexistente na exchange).
- **Fail-closed em toda consulta**: erro ao listar ordens abertas ou ao
  consultar uma ordem por id/clientOrderId levanta
  :class:`ReconciliationError` e NENHUMA ordem é enviada neste ciclo.
  "Não sei" nunca é tratado como "não existe" — só uma resposta
  definitiva de inexistência (``None`` dos callbacks de consulta)
  autoriza enviar.

Os callbacks de exchange são injetados (``fetch_open_orders_fn`` etc.)
para os testes rodarem com mocks, sem rede, sem credencial e sem CCXT.
"""

from __future__ import annotations

import hashlib
import logging
import math
import sqlite3
import time
from typing import Any, Callable, Optional

logger = logging.getLogger("trading_bot.position_store")

VALID_STATES = ("pending_buy", "open", "pending_sell")
VALID_MODES = ("dry_run", "testnet", "mainnet")
# Estados de ordem da exchange (CCXT) considerados terminais sem fill.
TERMINAL_NO_FILL = ("canceled", "cancelled", "expired", "rejected")
# Status locais de intenção ainda não resolvidos (exigem consulta antes
# de qualquer reenvio).
UNRESOLVED_INTENT_STATUSES = ("intent", "sent", "open")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trading_position (
    symbol TEXT NOT NULL,
    mode TEXT NOT NULL,
    state TEXT NOT NULL,
    entry_price REAL NOT NULL,
    quantity REAL NOT NULL,
    order_id TEXT,
    client_order_id TEXT,
    updated_at_ms INTEGER NOT NULL,
    PRIMARY KEY (symbol, mode)
);
CREATE TABLE IF NOT EXISTS trading_order_intents (
    client_order_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    mode TEXT NOT NULL,
    side TEXT NOT NULL,
    cycle_key TEXT NOT NULL,
    quantity REAL NOT NULL,
    price REAL NOT NULL,
    order_id TEXT,
    status TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trading_intents_cycle
    ON trading_order_intents (symbol, mode, side, cycle_key);
CREATE INDEX IF NOT EXISTS idx_trading_intents_unresolved
    ON trading_order_intents (symbol, mode, side, status);
"""


class PositionStoreError(RuntimeError):
    """Estado persistido inválido/corrompido — nunca descartar em silêncio."""


class ReconciliationError(RuntimeError):
    """Consulta à exchange falhou/ambígua: fail-closed, não enviar ordem."""


def _now_ms() -> int:
    return int(time.time() * 1000)


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Cria as tabelas (idempotente) com durabilidade forte."""
    # WAL + FULL: a intenção/posição precisa sobreviver a queda do
    # processo (e do SO) — é a última barreira contra ordem duplicada.
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA busy_timeout=5000")
    except sqlite3.Error as exc:  # ex.: banco somente leitura
        raise PositionStoreError(f"SQLite indisponível para posição: {exc}") from exc
    conn.executescript(_SCHEMA)
    conn.commit()


def make_client_order_id(
    mode: str, symbol: str, side: str, cycle_key: str, attempt: int = 0
) -> str:
    """``newClientOrderId`` determinístico por modo/par/lado/ciclo.

    Mesmo ciclo + mesmo sinal => mesmo id (idempotência); ``attempt``
    só avança após terminal sem fill confirmado. Formato aceito pela
    Binance (``^[.A-Z:/a-z0-9_-]{1,36}$``): ``mbt-`` + 32 hex = 36.
    """
    if side not in ("buy", "sell"):
        raise ValueError(f"Lado inválido: {side!r}")
    if mode not in VALID_MODES:
        raise ValueError(f"Modo inválido: {mode!r}")
    material = f"{mode}|{symbol}|{side}|{cycle_key}|{attempt}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"mbt-{digest[:32]}"


def _validate_position_dict(pos: dict[str, Any]) -> dict[str, Any]:
    state = pos.get("state")
    if state not in VALID_STATES:
        raise PositionStoreError(f"Estado de posição inválido persistido: {state!r}")
    try:
        entry = float(pos["entry_price"])
        qty = float(pos["quantity"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PositionStoreError(f"Posição persistida ilegível: {pos!r}") from exc
    if not (math.isfinite(entry) and math.isfinite(qty)) or entry <= 0 or qty <= 0:
        raise PositionStoreError(
            f"Posição persistida com valores inválidos: entry={entry} qty={qty}"
        )
    return {
        "state": state,
        "entry_price": entry,
        "quantity": qty,
        "order_id": str(pos["order_id"]) if pos.get("order_id") else None,
        "client_order_id": (
            str(pos["client_order_id"]) if pos.get("client_order_id") else None
        ),
    }


def save_position(
    conn: sqlite3.Connection, symbol: str, mode: str, position: Optional[dict[str, Any]]
) -> None:
    """Grava (ou limpa, se ``position`` None/sem estado) a posição.

    Chamado em TODA transição, antes de enviar ordem à exchange.
    Falha de escrita levanta :class:`PositionStoreError` — o chamador
    não deve enviar ordem sem a posição/intenção persistida.
    """
    if mode not in VALID_MODES:
        raise ValueError(f"Modo inválido: {mode!r}")
    try:
        if not position or not position.get("state"):
            conn.execute(
                "DELETE FROM trading_position WHERE symbol = ? AND mode = ?",
                (symbol, mode),
            )
        else:
            pos = _validate_position_dict(position)
            conn.execute(
                """
                INSERT INTO trading_position
                    (symbol, mode, state, entry_price, quantity,
                     order_id, client_order_id, updated_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, mode) DO UPDATE SET
                    state = excluded.state,
                    entry_price = excluded.entry_price,
                    quantity = excluded.quantity,
                    order_id = excluded.order_id,
                    client_order_id = excluded.client_order_id,
                    updated_at_ms = excluded.updated_at_ms
                """,
                (
                    symbol,
                    mode,
                    pos["state"],
                    pos["entry_price"],
                    pos["quantity"],
                    pos["order_id"],
                    pos["client_order_id"],
                    _now_ms(),
                ),
            )
        conn.commit()
    except sqlite3.Error as exc:
        raise PositionStoreError(f"Falha ao persistir posição: {exc}") from exc


def load_position(
    conn: sqlite3.Connection, symbol: str, mode: str
) -> Optional[dict[str, Any]]:
    """Posição persistida do par/modo, ou None se nunca houve.

    Linha corrompida levanta :class:`PositionStoreError` (fail-closed):
    descartar em silêncio recriaria o bug da posição órfã.
    """
    row = conn.execute(
        "SELECT state, entry_price, quantity, order_id, client_order_id "
        "FROM trading_position WHERE symbol = ? AND mode = ?",
        (symbol, mode),
    ).fetchone()
    if row is None:
        return None
    return _validate_position_dict(
        {
            "state": row[0],
            "entry_price": row[1],
            "quantity": row[2],
            "order_id": row[3],
            "client_order_id": row[4],
        }
    )


def record_order_intent(
    conn: sqlite3.Connection,
    *,
    client_order_id: str,
    symbol: str,
    mode: str,
    side: str,
    cycle_key: str,
    quantity: float,
    price: float,
) -> dict[str, Any]:
    """Registra a intenção ANTES do envio (idempotente por client id)."""
    if not (math.isfinite(quantity) and math.isfinite(price)) or quantity <= 0 or price <= 0:
        raise PositionStoreError(
            f"Intenção de ordem inválida: qty={quantity} price={price}"
        )
    existing = get_order_intent(conn, client_order_id)
    if existing is not None:
        if (
            existing["symbol"] != symbol
            or existing["mode"] != mode
            or existing["side"] != side
        ):
            raise PositionStoreError(
                "client_order_id já registrado para outro par/modo/lado."
            )
        return existing
    now = _now_ms()
    try:
        conn.execute(
            """
            INSERT INTO trading_order_intents
                (client_order_id, symbol, mode, side, cycle_key, quantity,
                 price, order_id, status, created_at_ms, updated_at_ms)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'intent', ?, ?)
            """,
            (client_order_id, symbol, mode, side, cycle_key, quantity, price, now, now),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        # Corrida de uso único (ESP-11, 29/12/2026): outro registro do
        # mesmo client_order_id venceu a inserção entre a conferência e
        # o INSERT. A restrição única da chave primária é a trava; quem
        # perdeu relê a intenção vencedora e a devolve, sem duplicar a
        # ordem e sem transformar a repetição em erro.
        conn.rollback()
        vencedora = get_order_intent(conn, client_order_id)
        if vencedora is None:
            raise PositionStoreError(
                "Intenção de ordem colidiu e sumiu na releitura."
            ) from None
        if (
            vencedora["symbol"] != symbol
            or vencedora["mode"] != mode
            or vencedora["side"] != side
        ):
            raise PositionStoreError(
                "client_order_id já registrado para outro par/modo/lado."
            ) from None
        return vencedora
    except sqlite3.Error as exc:
        raise PositionStoreError(f"Falha ao registrar intenção de ordem: {exc}") from exc
    intent = get_order_intent(conn, client_order_id)
    assert intent is not None  # acabou de ser inserida
    return intent


def get_order_intent(
    conn: sqlite3.Connection, client_order_id: str
) -> Optional[dict[str, Any]]:
    row = conn.execute(
        "SELECT client_order_id, symbol, mode, side, cycle_key, quantity, "
        "price, order_id, status FROM trading_order_intents "
        "WHERE client_order_id = ?",
        (client_order_id,),
    ).fetchone()
    if row is None:
        return None
    keys = (
        "client_order_id", "symbol", "mode", "side", "cycle_key",
        "quantity", "price", "order_id", "status",
    )
    return dict(zip(keys, row))


def update_order_intent(
    conn: sqlite3.Connection,
    client_order_id: str,
    *,
    status: str,
    order_id: Optional[str] = None,
) -> None:
    try:
        if order_id is not None:
            conn.execute(
                "UPDATE trading_order_intents SET status = ?, order_id = ?, "
                "updated_at_ms = ? WHERE client_order_id = ?",
                (status, str(order_id), _now_ms(), client_order_id),
            )
        else:
            conn.execute(
                "UPDATE trading_order_intents SET status = ?, updated_at_ms = ? "
                "WHERE client_order_id = ?",
                (status, _now_ms(), client_order_id),
            )
        conn.commit()
    except sqlite3.Error as exc:
        raise PositionStoreError(f"Falha ao atualizar intenção de ordem: {exc}") from exc


def _intents_for(
    conn: sqlite3.Connection, symbol: str, mode: str, side: str,
    *, cycle_key: Optional[str] = None, unresolved_only: bool = False,
) -> list[dict[str, Any]]:
    sql = (
        "SELECT client_order_id FROM trading_order_intents "
        "WHERE symbol = ? AND mode = ? AND side = ?"
    )
    params: list[Any] = [symbol, mode, side]
    if cycle_key is not None:
        sql += " AND cycle_key = ?"
        params.append(cycle_key)
    if unresolved_only:
        marks = ",".join("?" for _ in UNRESOLVED_INTENT_STATUSES)
        sql += f" AND status IN ({marks})"
        params.extend(UNRESOLVED_INTENT_STATUSES)
    sql += " ORDER BY created_at_ms, client_order_id"
    ids = [r[0] for r in conn.execute(sql, params).fetchall()]
    return [i for i in (get_order_intent(conn, cid) for cid in ids) if i is not None]


def _order_status(order: dict[str, Any]) -> str:
    return str(order.get("status") or "").lower()


def _order_client_id(order: dict[str, Any]) -> Optional[str]:
    cid = order.get("clientOrderId") or order.get("client_order_id")
    if not cid and isinstance(order.get("info"), dict):
        cid = order["info"].get("clientOrderId")
    return str(cid) if cid else None


def _fill_price(order: dict[str, Any], fallback: float) -> float:
    for key in ("average", "price"):
        value = order.get(key)
        if value:
            try:
                parsed = float(value)
            except (TypeError, ValueError):
                continue  # preco ilegivel nesta chave: tenta a proxima, sem inventar valor
            if math.isfinite(parsed) and parsed > 0:
                return parsed
    return fallback


def _query_by_client_id(
    fetch_by_client_id_fn: Callable[[str], Optional[dict[str, Any]]],
    client_order_id: str,
) -> Optional[dict[str, Any]]:
    """Consulta por clientOrderId: None = inexistência DEFINITIVA.

    Qualquer exceção vira :class:`ReconciliationError` (fail-closed).
    """
    try:
        order = fetch_by_client_id_fn(client_order_id)
    except ReconciliationError:
        raise
    except Exception as exc:  # noqa: BLE001 - erro de consulta = fail-closed
        raise ReconciliationError(
            f"Consulta por clientOrderId falhou ({exc}); nenhuma ordem "
            "será enviada neste ciclo."
        ) from exc
    if order is not None and not isinstance(order, dict):
        raise ReconciliationError("Resposta malformada na consulta por clientOrderId.")
    return order


def _resolve_unresolved_intents(
    conn: sqlite3.Connection,
    *,
    symbol: str,
    mode: str,
    side: str,
    fetch_by_client_id_fn: Callable[[str], Optional[dict[str, Any]]],
) -> Optional[dict[str, Any]]:
    """Resolve intenções não resolvidas do lado ANTES de enviar outra.

    Retorna a ordem adotável (aberta ou preenchida) se alguma intenção
    anterior existir na exchange; None se todas foram confirmadas
    terminais/inexistentes. Erro de consulta => ReconciliationError.
    """
    for intent in _intents_for(conn, symbol, mode, side, unresolved_only=True):
        cid = intent["client_order_id"]
        order = _query_by_client_id(fetch_by_client_id_fn, cid)
        if order is None:
            # Inexistência definitiva: nunca chegou à exchange.
            update_order_intent(conn, cid, status="not_sent")
            continue
        status = _order_status(order)
        if status in TERMINAL_NO_FILL:
            update_order_intent(
                conn, cid, status=status, order_id=order.get("id")
            )
            continue
        if status in ("open", "closed"):
            update_order_intent(
                conn, cid, status=status, order_id=order.get("id")
            )
            return order
        raise ReconciliationError(
            f"Ordem {cid} com status desconhecido {status!r}; fail-closed."
        )
    return None


def submit_order_idempotent(
    conn: sqlite3.Connection,
    *,
    symbol: str,
    mode: str,
    side: str,
    quantity: float,
    price: float,
    cycle_key: str,
    fetch_open_orders_fn: Callable[[], list[dict[str, Any]]],
    fetch_by_client_id_fn: Callable[[str], Optional[dict[str, Any]]],
    execute_fn: Callable[[str], Optional[dict[str, Any]]],
    before_send_fn: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """Envia uma ordem sem duplicar, ou adota a existente. Fail-closed.

    Retorna dict com ``action``:
    - ``sent``: ordem nova enviada (``order``/``client_order_id``);
    - ``adopted_open`` / ``adopted_closed``: já existia na exchange
      (mesmo lado aberta, ou intenção anterior resolvida) — nada novo
      foi enviado;
    - ``blocked``: consulta falhou ou envio ambíguo — nada (mais) foi
      enviado neste ciclo; o próximo ciclo reconcilia pela intenção.

    ``before_send_fn(client_order_id)`` roda depois de registrar a
    intenção e antes de enviar (o chamador persiste a posição
    pendente ali). Se levantar, nada é enviado.
    """
    # 0) Intenções anteriores não resolvidas (crash/erro ambíguo):
    #    consultar por clientOrderId antes de qualquer reenvio.
    try:
        previous = _resolve_unresolved_intents(
            conn, symbol=symbol, mode=mode, side=side,
            fetch_by_client_id_fn=fetch_by_client_id_fn,
        )
    except ReconciliationError as exc:
        logger.error("Reconciliação fail-closed (%s %s): %s", side, symbol, exc)
        return {"action": "blocked", "order": None,
                "client_order_id": None, "reason": str(exc)}
    if previous is not None:
        action = "adopted_closed" if _order_status(previous) == "closed" else "adopted_open"
        return {"action": action, "order": previous,
                "client_order_id": _order_client_id(previous), "reason": ""}

    # 1) Ordens abertas do mesmo lado: adotar, nunca duplicar. Erro na
    #    consulta = blocked (nunca tratar erro como lista vazia).
    try:
        open_orders = fetch_open_orders_fn()
    except Exception as exc:  # noqa: BLE001 - fail-closed
        logger.error(
            "Consulta de ordens abertas falhou (%s %s): %s — nenhuma "
            "ordem enviada neste ciclo.", side, symbol, exc,
        )
        return {"action": "blocked", "order": None,
                "client_order_id": None, "reason": str(exc)}
    if not isinstance(open_orders, list) or any(
        not isinstance(o, dict) for o in open_orders
    ):
        return {"action": "blocked", "order": None, "client_order_id": None,
                "reason": "resposta malformada de ordens abertas"}
    for order_atual in open_orders:
        if str(order_atual.get("side", "")).lower() == side:
            cid = _order_client_id(order_atual)
            if cid:
                record_order_intent(
                    conn, client_order_id=cid, symbol=symbol, mode=mode,
                    side=side, cycle_key=cycle_key,
                    quantity=float(order_atual.get("amount") or quantity),
                    price=float(order_atual.get("price") or price),
                )
                update_order_intent(conn, cid, status="open", order_id=order_atual.get("id"))
            return {"action": "adopted_open", "order": order_atual,
                    "client_order_id": cid, "reason": ""}

    # 2) Id determinístico do ciclo; tentativa avança só sobre
    #    terminais sem fill já confirmados neste ciclo.
    cycle_intents = _intents_for(conn, symbol, mode, side, cycle_key=cycle_key)
    attempt = len(cycle_intents)
    client_order_id = make_client_order_id(mode, symbol, side, cycle_key, attempt)

    # 3) Intenção + posição pendente persistidas ANTES do envio.
    record_order_intent(
        conn, client_order_id=client_order_id, symbol=symbol, mode=mode,
        side=side, cycle_key=cycle_key, quantity=quantity, price=price,
    )
    if before_send_fn is not None:
        before_send_fn(client_order_id)

    # 4) Envio com newClientOrderId. Retorno None/exceção é AMBÍGUO
    #    (a exchange pode ter aceitado): a intenção fica não resolvida
    #    e o próximo ciclo consulta por clientOrderId antes de reenviar.
    try:
        order: dict[str, Any] | None = execute_fn(client_order_id)
    except Exception as exc:  # noqa: BLE001 - ambíguo, fail-closed
        logger.error("Envio ambíguo (%s %s): %s", side, symbol, exc)
        return {"action": "blocked", "order": None,
                "client_order_id": client_order_id, "reason": str(exc)}
    if not isinstance(order, dict) or not order.get("id"):
        logger.error(
            "Envio sem confirmação (%s %s, clientOrderId=%s): tratando "
            "como ambíguo; próximo ciclo reconcilia antes de reenviar.",
            side, symbol, client_order_id,
        )
        return {"action": "blocked", "order": None,
                "client_order_id": client_order_id,
                "reason": "envio sem confirmação da exchange"}
    update_order_intent(
        conn, client_order_id, status=_order_status(order) or "sent",
        order_id=order.get("id"),
    )
    return {"action": "sent", "order": order,
            "client_order_id": client_order_id, "reason": ""}


def _adopted_fields(order: dict[str, Any]) -> tuple[float, float]:
    """(preço, quantidade) de uma ordem adotada — inválido é ambíguo."""
    price = _fill_price(order, 0.0)
    try:
        qty = float(order.get("filled") or order.get("amount") or 0)
    except (TypeError, ValueError):
        qty = 0.0
    if price <= 0 or not math.isfinite(qty) or qty <= 0:
        raise ReconciliationError(
            "Ordem adotada sem preço/quantidade válidos; fail-closed."
        )
    return price, qty


def reconcile_startup(
    conn: sqlite3.Connection,
    *,
    symbol: str,
    mode: str,
    position: Optional[dict[str, Any]],
    fetch_open_orders_fn: Callable[[], list[dict[str, Any]]],
    fetch_by_client_id_fn: Callable[[str], Optional[dict[str, Any]]],
    fetch_by_id_fn: Callable[[str], Optional[dict[str, Any]]],
) -> Optional[dict[str, Any]]:
    """Reconcilia posição persistida × exchange na inicialização.

    Retorna a posição reconciliada (ou None) já persistida. Qualquer
    erro/ambiguidade de consulta levanta :class:`ReconciliationError`
    e o chamador NÃO envia ordem alguma até reconciliar (fail-closed).

    Casos:
    - pendente persistida: consulta a ordem (clientOrderId, senão id);
      aberta mantém pendente, preenchida vira aberta (compra) ou
      encerra (venda), terminal sem fill limpa (compra) ou volta a
      aberta (venda), inexistente definitiva idem;
    - aberta persistida sem ordem aberta: retoma stop/take (o restart
      não perde mais a posição); com venda aberta, adota pendente;
    - sem posição e com ordem aberta órfã: adota como pendente em vez
      de abrir outra;
    - intenção não resolvida sem posição (crash entre intenção e
      envio): consulta por clientOrderId e adota se existir.
    """
    try:
        open_orders = fetch_open_orders_fn()
    except Exception as exc:  # noqa: BLE001 - fail-closed
        raise ReconciliationError(
            f"Consulta de ordens abertas na inicialização falhou: {exc}"
        ) from exc
    if not isinstance(open_orders, list) or any(
        not isinstance(o, dict) for o in open_orders
    ):
        raise ReconciliationError("Resposta malformada de ordens abertas.")

    def persist(pos: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        save_position(conn, symbol, mode, pos)
        return pos

    if position and position.get("state") in ("pending_buy", "pending_sell"):
        side = "buy" if position["state"] == "pending_buy" else "sell"
        order: Optional[dict[str, Any]] = None
        if position.get("client_order_id"):
            order = _query_by_client_id(
                fetch_by_client_id_fn, position["client_order_id"]
            )
        elif position.get("order_id"):
            try:
                order = fetch_by_id_fn(position["order_id"])
            except Exception as exc:  # noqa: BLE001 - fail-closed
                raise ReconciliationError(
                    f"Consulta da ordem pendente falhou: {exc}"
                ) from exc
        else:
            raise ReconciliationError(
                "Posição pendente persistida sem order_id nem "
                "client_order_id — ambígua, fail-closed."
            )
        if order is None:
            # Inexistência definitiva: a ordem nunca chegou à exchange.
            if position.get("client_order_id"):
                update_order_intent(
                    conn, position["client_order_id"], status="not_sent"
                )
            logger.warning(
                "Ordem pendente %s inexistente na exchange; %s.",
                position.get("client_order_id") or position.get("order_id"),
                "descartando compra" if side == "buy" else "posição volta a aberta",
            )
            if side == "buy":
                return persist(None)
            return persist({**position, "state": "open",
                            "order_id": None, "client_order_id": None})
        status = _order_status(order)
        if position.get("client_order_id"):
            update_order_intent(
                conn, position["client_order_id"],
                status=status or "sent", order_id=order.get("id"),
            )
        if status == "open":
            return persist({
                **position,
                "order_id": str(order.get("id") or position.get("order_id") or "") or None,
                "client_order_id": _order_client_id(order) or position.get("client_order_id"),
            })
        if status == "closed":
            if side == "buy":
                return persist({
                    "state": "open",
                    "entry_price": _fill_price(order, position["entry_price"]),
                    "quantity": float(order.get("filled") or order.get("amount")
                                      or position["quantity"]),
                    "order_id": None,
                    "client_order_id": None,
                })
            return persist(None)
        if status in TERMINAL_NO_FILL:
            if side == "buy":
                return persist(None)
            return persist({**position, "state": "open",
                            "order_id": None, "client_order_id": None})
        raise ReconciliationError(
            f"Ordem pendente com status desconhecido {status!r}; fail-closed."
        )

    if position and position.get("state") == "open":
        sells = [o for o in open_orders
                 if str(o.get("side", "")).lower() == "sell"]
        buys = [o for o in open_orders
                if str(o.get("side", "")).lower() == "buy"]
        if buys:
            # Compra aberta com posição já aberta: duplicidade potencial
            # — não abrir nada novo até o operador resolver.
            raise ReconciliationError(
                "Compra aberta na exchange com posição já aberta "
                "persistida — fail-closed até resolução manual."
            )
        if sells:
            order = sells[0]
            return persist({
                **position,
                "state": "pending_sell",
                "order_id": str(order.get("id")) if order.get("id") else None,
                "client_order_id": _order_client_id(order),
            })
        logger.info("Posição aberta retomada do estado persistido (restart).")
        return persist(position)

    # Sem posição: intenções não resolvidas primeiro (crash no envio),
    # depois ordens abertas órfãs.
    for side in ("buy", "sell"):
        adopted = _resolve_unresolved_intents(
            conn, symbol=symbol, mode=mode, side=side,
            fetch_by_client_id_fn=fetch_by_client_id_fn,
        )
        if adopted is not None:
            status = _order_status(adopted)
            if side == "buy" and status == "closed":
                entry, qty = _adopted_fields(adopted)
                return persist({
                    "state": "open",
                    "entry_price": entry,
                    "quantity": qty,
                    "order_id": None,
                    "client_order_id": None,
                })
            if side == "sell" and status == "closed":
                return persist(None)
            entry, qty = _adopted_fields(adopted)
            return persist({
                "state": "pending_buy" if side == "buy" else "pending_sell",
                "entry_price": entry,
                "quantity": qty,
                "order_id": str(adopted.get("id")) if adopted.get("id") else None,
                "client_order_id": _order_client_id(adopted),
            })

    if open_orders:
        order = open_orders[0]
        side = str(order.get("side", "")).lower()
        if side not in ("buy", "sell"):
            raise ReconciliationError(
                f"Ordem aberta órfã com lado desconhecido {side!r}; fail-closed."
            )
        if len(open_orders) > 1:
            logger.warning(
                "%d ordens abertas órfãs em %s; adotando a primeira e "
                "bloqueando novas aberturas.", len(open_orders), symbol,
            )
        entry, qty = _adopted_fields(order)
        cid = _order_client_id(order)
        if cid:
            record_order_intent(
                conn, client_order_id=cid, symbol=symbol, mode=mode, side=side,
                cycle_key="startup-orphan",
                quantity=qty,
                price=entry,
            )
            update_order_intent(conn, cid, status="open", order_id=order.get("id"))
        return persist({
            "state": "pending_buy" if side == "buy" else "pending_sell",
            "entry_price": entry,
            "quantity": qty,
            "order_id": str(order.get("id")) if order.get("id") else None,
            "client_order_id": cid,
        })

    return persist(None)
