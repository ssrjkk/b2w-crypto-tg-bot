"""Refresh the static Kraken archive from closed USD candles. Run manually before publication."""

import json
import math
import time
from pathlib import Path
from urllib.request import urlopen

SYMBOLS = ("BTC", "ETH", "SOL", "LINK", "AVAX", "ADA", "DOGE", "XRP")
DEST = Path(__file__).resolve().parents[1] / "docs/assets/kraken-snapshot.js"


def candles(symbol, interval):
    pair = ("XBT" if symbol == "BTC" else symbol) + "USD"
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}"
    with urlopen(url, timeout=15) as response:
        data = json.load(response)
    if data["error"]:
        raise ValueError(data["error"])
    (rows,) = (items for name, items in data["result"].items() if name != "last")
    # Kraken always includes the unfinished interval as the last row.
    result = {}
    for row in rows[:-1]:
        o, h, low, c, v = (float(row[i]) for i in (1, 2, 3, 4, 6))
        if not (0 < low <= min(o, c) <= max(o, c) <= h and v >= 0):
            raise ValueError(f"Invalid candle for {symbol}")
        if not math.isfinite(h) or not math.isfinite(v):
            raise ValueError(f"Non-finite value for {symbol}")
        result[int(row[0])] = [o, h, low, c, v]
    time.sleep(1)
    return result


def main():
    hourly = {s: candles(s, 60) for s in SYMBOLS}
    end = min(max(rows) for rows in hourly.values()) + 3600
    if not 0 <= time.time() - end < 7200:
        raise ValueError("Expected a recent closed hourly candle")
    snapshot = {"end": end * 1000, "series": {}, "day": {}}
    for s in SYMBOLS:
        short = candles(s, 5)
        snapshot["series"][s] = [hourly[s][end - i * 3600] for i in range(672, 0, -1)]
        snapshot["day"][s] = [short[end - i * 300] for i in range(288, 0, -1)]
        if snapshot["series"][s][-1][3] != snapshot["day"][s][-1][3]:
            raise ValueError(f"Inconsistent close for {s}")
    header = (
        "// Kraken USD hourly and 5-minute OHLCV. Completed candles only, oldest first. "
        "Time is the closing boundary in UTC milliseconds.\nwindow.b2wSnapshot="
    )
    payload = header + json.dumps(snapshot, separators=(",", ":")) + ";\n"
    DEST.write_bytes(payload.encode())


if __name__ == "__main__":
    main()
