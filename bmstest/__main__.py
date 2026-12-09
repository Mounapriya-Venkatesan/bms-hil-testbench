"""Command line: python -m bmstest run --suite ... --bms-config ... --out ..."""

from __future__ import annotations

import argparse
import sys

from . import report
from .bms import BMSConfig
from .harness import run_suite


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bmstest", description="Closed-loop BMS functional test bench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a test suite against a BMS configuration")
    r.add_argument("--suite", default="suites/protection_suite.json")
    r.add_argument("--bms-config", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--only", nargs="*", help="run only these case ids")
    r.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)

    cfg = BMSConfig.load(a.bms_config)
    results, logs = run_suite(a.suite, cfg, only=a.only)
    path = report.write(results, logs, cfg, a.suite, a.out, plots=not a.no_plots)
    for x in results:
        resp = x["metrics"].get("response_s")
        print(f"{'PASS' if x['passed'] else 'FAIL'}  {x['id']}  {x['title']}" + (f"  (response {resp:+.2f} s)" if resp is not None else ""))
    print(f"{sum(x['passed'] for x in results)}/{len(results)} passed; report: {path}")
    return 0 if all(x["passed"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main())
