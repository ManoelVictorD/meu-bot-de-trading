"""Utilitários compartilhados do bot: logging seguro, leitura de ambiente e retry.

Regras de segurança aplicadas aqui:
- Nenhum segredo (chave de API, token) jamais aparece em log. Um filtro de
  logging substitui os valores conhecidos das variáveis de ambiente por
  ``***REDACTED***`` antes de qualquer linha ser emitida.
- Nenhuma função deste módulo importa dependência pesada (tensorflow, ccxt),
  para que os testes unitários rodem apenas com a biblioteca padrão.
"""

from __future__ import annotations

import functools
import logging
import traceback
import os
import time
from typing import Any, Callable, Optional, TypeVar

# Variáveis de ambiente cujos valores NUNCA podem vazar em logs.
_SECRET_ENV_VARS = ("BINANCE_API_KEY", "BINANCE_API_SECRET", "TELEGRAM_BOT_TOKEN")

F = TypeVar("F", bound=Callable[..., Any])


def collect_secret_values() -> list[str]:
    """Retorna os valores de segredos presentes no ambiente (para redação)."""
    values = []
    for name in _SECRET_ENV_VARS:
        value = os.getenv(name)
        if value:
            values.append(value)
    return values


def redact_secrets(text: str, secrets: Optional[list[str]] = None) -> str:
    """Substitui ocorrências literais de segredos por ``***REDACTED***``."""
    if secrets is None:
        secrets = collect_secret_values()
    redacted = text
    for secret in secrets:
        if secret and len(secret) >= 4:
            redacted = redacted.replace(secret, "***REDACTED***")
    return redacted


class SecretRedactingFilter(logging.Filter):
    """Filtro de logging que remove valores de segredos das mensagens.

    Os valores são re-coletados do ambiente a cada registro de log (não
    apenas na criação do filtro): segredos definidos depois de
    ``setup_logging()`` — ex.: ``load_dotenv()`` tardio ou rotação de
    chaves — continuam sendo mascarados. A leitura é só de ``os.getenv``
    (barata e sem efeitos colaterais).
    """

    def __init__(self, secrets: Optional[list[str]] = None) -> None:
        super().__init__()
        self._secrets = secrets if secrets is not None else collect_secret_values()

    def filter(self, record: logging.LogRecord) -> bool:
        # Re-coleta a cada chamada: valores novos no ambiente passam a ser
        # mascarados sem precisar recriar o filtro/handler.
        secrets = list(dict.fromkeys(self._secrets + collect_secret_values()))
        if record.args:
            try:
                record.msg = redact_secrets(str(record.getMessage()), secrets)
                record.args = ()
            except Exception:  # nosec B110 - a redação nunca pode quebrar o log:
                # se a própria máscara falhar, o registro segue sem mascarar
                # (o filtro é defensivo por desenho; falhar aqui derrubaria
                # o logging do bot inteiro). Registrado em docs/architecture.md.
                pass
        elif isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg, secrets)
        # O traceback (logger.exception) também pode conter o segredo na
        # mensagem da exceção — formata, mascara e grava em exc_text,
        # zerando exc_info para o formatter não reemitir o original (A11).
        if record.exc_info and record.exc_info[0] is not None:
            try:
                texto = "".join(traceback.format_exception(*record.exc_info))
                record.exc_text = redact_secrets(texto, secrets)
                record.exc_info = None
            except Exception:  # nosec B110 - redação defensiva, ver acima
                pass
        elif record.exc_text:
            record.exc_text = redact_secrets(record.exc_text, secrets)
        return True


def setup_logging(level: str = "INFO", log_file: str = "bot.log") -> logging.Logger:
    """Configura logging para console + arquivo, com redação de segredos.

    O arquivo ``bot.log`` registra o histórico de execução; o console mostra
    o essencial. Segredos carregados do ambiente são mascarados em ambos.
    """
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger = logging.getLogger("trading_bot")
    logger.setLevel(numeric_level)
    logger.propagate = False

    if logger.handlers:
        return logger

    secrets_filter = SecretRedactingFilter()
    formatter = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.addFilter(secrets_filter)
    logger.addHandler(console)

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    file_handler.addFilter(secrets_filter)
    logger.addHandler(file_handler)

    return logger


def get_env_str(name: str, default: str = "", *, required: bool = False) -> str:
    """Lê uma variável de ambiente como string (com valor padrão opcional)."""
    value = os.getenv(name, default)
    if required and not value:
        raise ValueError(
            f"Variável de ambiente obrigatória não definida: {name}. "
            f"Copie .env.example para .env e preencha o valor."
        )
    return value


def get_env_float(name: str, default: float) -> float:
    """Lê uma variável de ambiente como float; erro claro se o valor for inválido."""
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Variável {name} deve ser um número (recebido: {raw!r}).") from exc


def get_env_int(name: str, default: int) -> int:
    """Lê uma variável de ambiente como int; erro claro se o valor for inválido."""
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Variável {name} deve ser um número inteiro (recebido: {raw!r}).") from exc


def get_env_bool(name: str, default: bool) -> bool:
    """Lê uma variável de ambiente como booleano.

    Aceita: true/false, 1/0, yes/no, on/off (insensível a maiúsculas).
    """
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    normalized = raw.strip().lower()
    if normalized in ("true", "1", "yes", "y", "on"):
        return True
    if normalized in ("false", "0", "no", "n", "off"):
        return False
    raise ValueError(
        f"Variável {name} deve ser booleana (true/false). Recebido: {raw!r}."
    )


def retry(
    attempts: int = 3,
    delay_seconds: float = 2.0,
    backoff_factor: float = 2.0,
    exceptions: tuple[type[Exception], ...] = (Exception,),
) -> Callable[[F], F]:
    """Decorador de retry com backoff exponencial para chamadas de rede.

    Uso típico: chamadas à API da exchange que podem falhar por instabilidade
    momentânea ou rate limit. A última exceção é relançada após as tentativas.
    """

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            delay = delay_seconds
            last_error: Optional[Exception] = None
            for attempt in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as exc:
                    last_error = exc
                    if attempt == attempts:
                        raise
                    logging.getLogger("trading_bot").warning(
                        "Tentativa %d/%d de %s falhou (%s). "
                        "Nova tentativa em %.1fs.",
                        attempt,
                        attempts,
                        func.__name__,
                        exc,
                        delay,
                    )
                    time.sleep(delay)
                    delay *= backoff_factor
            # Inalcançável na prática; mantido para o analisador de tipos.
            if last_error is not None:
                raise last_error
            return None

        return wrapper  # type: ignore[return-value]

    return decorator
