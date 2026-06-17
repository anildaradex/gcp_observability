"""
loadgen — generates continuous, varied traffic so there is always something to look at
in Cloud Trace / Logging / Monitoring. Not instrumented itself; it just drives the apps.

Usage:
    python apps/loadgen.py            # run forever
    python apps/loadgen.py --once     # one pass of each call, then exit (used by smoke test)
"""
import argparse
import random
import sys
import time

import httpx

GATEWAY = "http://localhost:8080"
TRADE_API = "http://localhost:8081"
MONOLITH = "http://localhost:8083"

SYMBOLS = ["SCHW", "AAPL", "MSFT", "GOOG", "NVDA", "BADSYM"]


def hit(client, method_desc, fn):
    try:
        r = fn()
        print(f"  {r.status_code}  {method_desc}")
    except Exception as exc:  # noqa: BLE001
        print(f"  ERR  {method_desc}: {exc}")


def one_pass(client):
    acct = f"ACC-{random.randint(1000, 9999)}"
    sym = random.choice(SYMBOLS)
    print(f"[pass] account={acct} symbol={sym}")
    # The hybrid cross-boundary call (the headline trace).
    hit(client, f"GET /statement/{acct}", lambda: client.get(f"{GATEWAY}/statement/{acct}", params={"symbol": sym}))
    # A pure-cloud trade (sometimes errors on purpose).
    hit(client, f"GET /trade {sym}", lambda: client.get(f"{TRADE_API}/trade", params={"symbol": sym, "qty": random.randint(1, 50)}))
    # A pure on-prem read.
    hit(client, f"GET /account/{acct}/balance", lambda: client.get(f"{MONOLITH}/account/{acct}/balance"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="single pass then exit")
    ap.add_argument("--interval", type=float, default=2.0, help="seconds between passes")
    args = ap.parse_args()

    with httpx.Client(timeout=10.0) as client:
        if args.once:
            one_pass(client)
            return 0
        print("loadgen running — Ctrl-C to stop")
        while True:
            one_pass(client)
            time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
