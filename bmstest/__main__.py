"""Command line: python -m bmstest run --suite ... --bms-config ... --out ..."""

from __future__ import annotations

import argparse
import sys

from . import report
from .bms import BMSConfig
from .harness import run_suite
from .hv import HVConfig, run_hv_suite


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bmstest", description="Closed-loop BMS functional test bench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a test suite against a BMS configuration")
    r.add_argument("--suite", default="suites/protection_suite.json")
    r.add_argument("--bms-config", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--only", nargs="*", help="run only these case ids")
    r.add_argument("--no-plots", action="store_true")
    f = sub.add_parser("sil", help="run the protection suite against the C++ firmware (host build or a board)")
    f.add_argument("--suite", default="suites/protection_suite.json")
    f.add_argument("--bms-config", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--port", help="serial port of a flashed Arduino (hardware in the loop); omit for host build")
    f.add_argument("--only", nargs="*")
    f.add_argument("--no-plots", action="store_true")
    h = sub.add_parser("hv", help="run the high-voltage suite (precharge, insulation, contactor weld)")
    h.add_argument("--suite", default="suites/hv_suite.json")
    h.add_argument("--hv-config", required=True)
    h.add_argument("--out", required=True)
    h.add_argument("--only", nargs="*")
    h.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "hv":
        hcfg = HVConfig.load(a.hv_config)
        results, logs = run_hv_suite(a.suite, hcfg, only=a.only)
        path = report.write_hv(results, logs, hcfg, a.suite, a.out, plots=not a.no_plots)
        for x in results:
            meas = ", ".join(f"{k}={v}" for k, v in x["metrics"].items())
            print(f"{'PASS' if x['passed'] else 'FAIL'}  {x['id']}  {x['title']}" + (f"  ({meas})" if meas else ""))
        print(f"{sum(x['passed'] for x in results)}/{len(results)} passed; report: {path}")
        return 0 if all(x["passed"] for x in results) else 1

    cfg = BMSConfig.load(a.bms_config)
    factory = None
    if a.cmd == "sil":
        from .sil import hardware_factory, sil_factory
        factory = hardware_factory(a.port) if a.port else sil_factory
        cfg.name = cfg.name + ("_hardware" if a.port else "_firmware_sil")
    results, logs = run_suite(a.suite, cfg, only=a.only, dut_factory=factory)
    path = report.write(results, logs, cfg, a.suite, a.out, plots=not a.no_plots)
    for x in results:
        resp = x["metrics"].get("response_s")
        print(f"{'PASS' if x['passed'] else 'FAIL'}  {x['id']}  {x['title']}" + (f"  (response {resp:+.2f} s)" if resp is not None else ""))
    print(f"{sum(x['passed'] for x in results)}/{len(results)} passed; report: {path}")
    return 0 if all(x["passed"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main())
