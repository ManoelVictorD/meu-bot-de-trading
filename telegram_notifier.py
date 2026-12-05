"""Alertas do bot via Telegram (python-telegram-bot).

O notificador é opcional e desabilitado por padrão: se ``TELEGRAM_BOT_TOKEN``
ou ``TELEGRAM_CHAT_ID`` não estiverem definidos no ambiente, todas as
chamadas viram no-ops com um aviso em log — o bot continua operando sem
Telegram. Nenhum segredo é registrado em log; falhas de envio nunca
interrompem o loop de trading.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

logger = logging.getLogger("trading_bot.telegram")


class TelegramNotifier:
    """Enviador de mensagens do Telegram com interface síncrona.

    A biblioteca python-telegram-bot (v20+) é assíncrona; este wrapper executa
    cada envio em seu próprio event loop para que o restante do bot (síncrono)
    não precise mudar.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        *,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._token = token or os.getenv("TELEGRAM_BOT_TOKEN")
        self._chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        self._timeout = timeout_seconds
        self.enabled = bool(self._token and self._chat_id)
        if self.enabled:
            logger.info("Notificações do Telegram ativadas.")
        else:
            logger.info(
                "Telegram desativado (defina TELEGRAM_BOT_TOKEN e "
                "TELEGRAM_CHAT_ID no .env para ativar os alertas)."
            )

    async def _send_async(self, text: str) -> None:
        from telegram import Bot

        bot = Bot(token=self._token)  # type: ignore[arg-type]
        await asyncio.wait_for(
            bot.send_message(chat_id=self._chat_id, text=text),  # type: ignore[arg-type]
            timeout=self._timeout,
        )

    def send(self, text: str) -> bool:
        """Envia uma mensagem. Retorna True se enviada; False se desativado/falha."""
        if not self.enabled:
            return False
        try:
            asyncio.run(self._send_async(text))
            return True
        except Exception as exc:  # noqa: BLE001 - notificação nunca pode quebrar o bot
            logger.warning("Falha ao enviar alerta do Telegram: %s", exc)
            return False

    # Atalhos com formatação padrão -------------------------------------
    def trade_opened(self, side: str, symbol: str, quantity: float, price: float) -> bool:
        return self.send(
            f"🟢 Ordem de {side} executada\n"
            f"Par: {symbol}\n"
            f"Quantidade: {quantity}\n"
            f"Preço: ${price:,.2f}"
        )

    def trade_closed(
        self, reason: str, symbol: str, quantity: float, price: float, pnl_pct: float
    ) -> bool:
        emoji = "🔴" if pnl_pct < 0 else "🟢"
        return self.send(
            f"{emoji} Posição encerrada ({reason})\n"
            f"Par: {symbol}\n"
            f"Quantidade: {quantity}\n"
            f"Preço de saída: ${price:,.2f}\n"
            f"Resultado: {pnl_pct:+.2f}%"
        )

    def error(self, message: str) -> bool:
        return self.send(f"🚨 Erro no bot de trading:\n{message}")
