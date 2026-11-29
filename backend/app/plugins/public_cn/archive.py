"""BaoStock archive for dated charts. Results are kept separate from 1m storage."""
from __future__ import annotations

import socket
import threading
import time
from datetime import date, datetime

import polars as pl

from app.data_providers.base import ProviderRequestError

_LOCK = threading.Lock()
_FIELDS = "date,time,code,open,high,low,close,volume,amount"


class _ArchiveSocket:
    """Give the SDK's socket reader a total timeout and explicit EOF."""

    def __init__(self, connection: socket.socket, deadline: float):
        self.connection = connection
        self.deadline = deadline

    def _apply_deadline(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("BaoStock request timed out")
        self.connection.settimeout(remaining)

    def send(self, data: bytes):
        self._apply_deadline()
        self.connection.sendall(data)

    def recv(self, size: int) -> bytes:
        self._apply_deadline()
        data = self.connection.recv(size)
        if not data:
            raise ConnectionError("BaoStock closed the connection")
        return data


def _query(code: str, day: date) -> list[list[str]]:
    # The SDK holds its session in module globals. Serialize only BaoStock calls and
    # install the bounded transport on that SDK, without changing Python socket defaults.
    if not _LOCK.acquire(timeout=6):
        raise ProviderRequestError("BaoStock 历史分时请求繁忙")
    try:
        import baostock as bs
        from baostock.common import contants, context
        from baostock.util.socketutil import SocketUtil

        deadline = time.monotonic() + 6
        endpoint = (contants.BAOSTOCK_SERVER_IP, contants.BAOSTOCK_SERVER_PORT)
        with socket.create_connection(endpoint, timeout=6) as connection:
            original_connect = SocketUtil.connect
            prior_socket = getattr(context, "default_socket", None)

            def connect(_self, _key):
                context.default_socket = _ArchiveSocket(connection, deadline)

            SocketUtil.connect = connect
            try:
                login = bs.login()
                if login.error_code != "0":
                    raise ProviderRequestError(f"BaoStock 历史行情连接失败 ({login.error_code})")
                result = bs.query_history_k_data_plus(
                    code, _FIELDS, start_date=day.isoformat(), end_date=day.isoformat(),
                    frequency="5", adjustflag="3",
                )
                rows = []
                while result.next():
                    rows.append(result.get_row_data())
                if result.error_code != "0":
                    raise ProviderRequestError(f"BaoStock 历史行情查询失败 ({result.error_code})")
                return rows
            finally:
                SocketUtil.connect = original_connect
                context.default_socket = prior_socket
    except (OSError, ImportError) as exc:
        raise ProviderRequestError("BaoStock 历史分时连接不可用") from exc
    finally:
        _LOCK.release()


def minute(symbol: str, day: date) -> pl.DataFrame:
    exchange = {"SH": "sh", "SZ": "sz"}.get(symbol[-2:])
    if exchange is None or len(symbol) != 9 or not symbol[:6].isascii() or not symbol[:6].isdigit():
        return pl.DataFrame()
    code = f"{exchange}.{symbol[:6]}"
    rows = []
    seen = set()
    try:
        for trace_date, stamp, trace_code, open_, high, low, close, volume, amount in _query(code, day):
            bar = datetime.strptime(stamp[:14], "%Y%m%d%H%M%S")
            seconds = bar.hour * 60 + bar.minute
            if (
                trace_code != code or trace_date != day.isoformat() or bar.date() != day
                or bar.second != 0 or bar.minute % 5 or bar in seen
                or not (575 <= seconds <= 690 or 785 <= seconds <= 900)
            ):
                raise ValueError("incorrect BaoStock code, date or timestamp")
            seen.add(bar)
            price_open, price_high, price_low, price_close, shares, turnover = map(
                float, (open_, high, low, close, volume, amount),
            )
            rows.append({"symbol": symbol, "datetime": bar, "open": price_open, "high": price_high,
                         "low": price_low, "close": price_close, "volume": shares / 100, "amount": turnover})
    except (TypeError, ValueError) as exc:
        raise ProviderRequestError("BaoStock 历史分时响应格式异常") from exc
    if not rows:
        return pl.DataFrame()
    frame = pl.DataFrame(rows)
    if not frame.select(
        pl.all_horizontal(pl.col("open", "high", "low", "close", "volume", "amount").is_finite())
        & (pl.col("low") > 0) & (pl.col("low") <= pl.min_horizontal("open", "close"))
        & (pl.col("high") >= pl.max_horizontal("open", "close"))
        & (pl.col("volume") >= 0) & (pl.col("amount") >= 0)
    ).to_series().all():
        raise ProviderRequestError("BaoStock 历史分时价格或成交量异常")
    return frame.sort("datetime")
