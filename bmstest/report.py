"""Write a Markdown test report, JSON results, and one plot per test case."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402


def plot_case(case_id: str, title: str, log: dict, cfg, out: Path) -> str:
    t = log["t"]
    fig, ax = plt.subplots(4, 1, figsize=(7, 7), sharex=True)
    ax[0].plot(t, log["i_cmd"], lw=0.8, label="requested")
    ax[0].plot(t, log["i_true"], lw=0.8, ls="--", label="actual")
    ax[0].set_ylabel("current (A)"); ax[0].legend(fontsize=7, loc="upper right")
    v = log["v_true"]
    ax[1].plot(t, v.max(axis=1), lw=0.8, label="max cell")
    ax[1].plot(t, v.min(axis=1), lw=0.8, label="min cell")
    ax[1].axhline(cfg.ov_v, c="r", ls=":", lw=0.8); ax[1].axhline(cfg.uv_v, c="r", ls=":", lw=0.8)
    ax[1].set_ylabel("cell V (true)"); ax[1].legend(fontsize=7, loc="upper right")
    ax[2].plot(t, log["temp_true"].max(axis=1), lw=0.8)
    ax[2].axhline(cfg.ot_c, c="r", ls=":", lw=0.8); ax[2].set_ylabel("max cell T (C)")
    ax[3].step(t, log["contactor"].astype(int), where="post", lw=0.9, label="contactor closed")
    ax[3].step(t, log["balance"].any(axis=1).astype(int) * 0.5, where="post", lw=0.9, label="balancing")
    ax[3].set_ylim(-0.1, 1.2); ax[3].set_ylabel("state"); ax[3].set_xlabel("time (s)")
    ax[3].legend(fontsize=7, loc="center right")
    fig.suptitle(f"{case_id}: {title} [{cfg.name}]", fontsize=9)
    fig.tight_layout()
    name = f"{case_id}.png"
    fig.savefig(out / name, dpi=90); plt.close(fig)
    return name


def write(results: list[dict], logs: dict, cfg, suite_path, out_dir, plots: bool = True) -> Path:
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    titles = {r["id"]: r["title"] for r in results}
    imgs = {cid: plot_case(cid, titles[cid], lg, cfg, out) for cid, lg in logs.items()} if plots else {}
    (out / "results.json").write_text(json.dumps({"bms_config": cfg.to_dict(), "results": results}, indent=2))
    n_pass = sum(r["passed"] for r in results)
    lines = [
        f"# BMS functional test report: {cfg.name}",
        "",
        f"- Generated: {dt.datetime.now().isoformat(timespec='seconds')}",
        f"- Suite: `{suite_path}` (simulated plant, illustrative sodium-ion cell parameters)",
        f"- Result: **{n_pass}/{len(results)} test cases passed**",
        "",
        "| Case | Test | Result | Response (s) | Failed checks |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        failed = "; ".join(f"{c['check']} ({c['detail']})" for c in r["checks"] if not c["passed"]) or "-"
        resp = r["metrics"].get("response_s", "-")
        lines.append(f"| {r['id']} | {r['title']} | {'PASS' if r['passed'] else 'FAIL'} | {resp} | {failed} |")
    lines += ["", "## Checks", ""]
    for r in results:
        lines.append(f"### {r['id']}: {r['title']} ({'PASS' if r['passed'] else 'FAIL'})")
        for c in r["checks"]:
            lines.append(f"- [{'x' if c['passed'] else ' '}] {c['check']}: {c['detail']}")
        if r["id"] in imgs:
            lines.append(f"\n![{r['id']}]({imgs[r['id']]})")
        lines.append("")
    p = out / "report.md"
    p.write_text("\n".join(lines))
    return p


def plot_hv_case(case_id: str, title: str, log: dict, cfg, out: Path) -> str:
    t = log["t"]
    fig, ax = plt.subplots(3, 1, figsize=(7, 6), sharex=True)
    ax[0].plot(t, log["v_link"], lw=0.9, label="DC link")
    ax[0].axhline(log["v_oc"], c="gray", ls=":", lw=0.8, label="pack (open circuit)")
    ax[0].set_ylabel("voltage (V)"); ax[0].legend(fontsize=7, loc="center right")
    ax[1].plot(t, log["i_pack"], lw=0.9); ax[1].set_ylabel("pack current (A)")
    for off, key in ((0.0, "main_neg"), (1.5, "pre"), (3.0, "main_pos")):
        ax[2].step(t, log[key].astype(int) + off, where="post", lw=0.9, label=key)
    ax[2].set_yticks([0.5, 2.0, 3.5]); ax[2].set_yticklabels(["main-", "precharge", "main+"])
    ax[2].set_xlabel("time (s)"); ax[2].set_ylabel("contactors")
    fig.suptitle(f"{case_id}: {title} [{cfg.name}]", fontsize=9)
    fig.tight_layout(); name = f"{case_id}.png"; fig.savefig(out / name, dpi=90); plt.close(fig)
    return name


def write_hv(results: list[dict], logs: dict, cfg, suite_path, out_dir, plots: bool = True) -> Path:
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    titles = {r["id"]: r["title"] for r in results}
    imgs = {cid: plot_hv_case(cid, titles[cid], lg, cfg, out) for cid, lg in logs.items()} if plots else {}
    (out / "results.json").write_text(json.dumps({"hv_config": cfg.to_dict(), "results": results}, indent=2))
    n_pass = sum(r["passed"] for r in results)
    lines = [f"# High-voltage test report: {cfg.name}", "",
             f"- Generated: {dt.datetime.now().isoformat(timespec='seconds')}",
             f"- Suite: `{suite_path}` (simulated ~1,200 V rack, illustrative parameters)",
             f"- Result: **{n_pass}/{len(results)} test cases passed**", "",
             "| Case | Test | Result | Measured | Failed checks |", "|---|---|---|---|---|"]
    for r in results:
        failed = "; ".join(f"{c['check']} ({c['detail']})" for c in r["checks"] if not c["passed"]) or "-"
        meas = ", ".join(f"{k}={v}" for k, v in r["metrics"].items()) or "-"
        lines.append(f"| {r['id']} | {r['title']} | {'PASS' if r['passed'] else 'FAIL'} | {meas} | {failed} |")
    lines += ["", "## Checks", ""]
    for r in results:
        lines.append(f"### {r['id']}: {r['title']} ({'PASS' if r['passed'] else 'FAIL'})")
        lines += [f"- [{'x' if c['passed'] else ' '}] {c['check']}: {c['detail']}" for c in r["checks"]]
        if r["id"] in imgs:
            lines.append(f"\n![{r['id']}]({imgs[r['id']]})")
        lines.append("")
    p = out / "report.md"; p.write_text("\n".join(lines)); return p
