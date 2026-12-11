"""Run every analysis, write out/results.json and the charts in docs/images."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from . import allocate, commitments, data, forecast, logs, waste

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "docs" / "images"
INK, MUTED, BLUE, ORANGE, GREEN = "#1f2937", "#6b7280", "#2563eb", "#ea580c", "#16a34a"


def _style(ax, title, ylabel=None):
    ax.set_title(title, loc="left", fontsize=12, color=INK, fontweight="bold")
    if ylabel:
        ax.set_ylabel(ylabel, color=MUTED)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=MUTED)
    ax.grid(axis="y", color="#e5e7eb", linewidth=0.8)
    ax.set_axisbelow(True)


def chart_forecast(r):
    h = pd.DataFrame(r["history"])
    f = pd.DataFrame(r["forecast"])
    hx = pd.PeriodIndex(h.month, freq="M").to_timestamp()
    fx = pd.PeriodIndex(f.month, freq="M").to_timestamp()
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=150)
    ax.plot(hx, h.total / 1e3, color=INK, lw=2, label="Actual monthly spend")
    ax.plot(hx, h.ai / 1e3, color=ORANGE, lw=2, label="AI / GPU spend (actual)")
    # start the forecast lines at the last actual month so they connect
    lx = hx[-1:].append(fx)
    last, last_ai = h.total.iloc[-1], h.ai.iloc[-1]
    f = pd.concat([pd.DataFrame([{"p10": last, "p50": last, "p90": last, "ai_p50": last_ai}]), f], ignore_index=True)
    fx = lx
    ax.fill_between(fx, f.p10 / 1e3, f.p90 / 1e3, color=BLUE, alpha=0.15, label="Forecast P10-P90")
    ax.plot(fx, f.p50 / 1e3, color=BLUE, lw=2, ls="--", label="Forecast P50")
    ax.plot(fx, f.ai_p50 / 1e3, color=ORANGE, lw=2, ls="--", label="AI / GPU forecast")
    _style(ax, "Cloud spend: ski-season pattern plus a separate AI line", "$ thousands per month")
    ax.legend(frameon=False, fontsize=8, loc="upper left", ncol=2)
    fig.tight_layout()
    fig.savefig(IMG / "forecast.png")
    plt.close(fig)


def chart_commitment(p):
    c = pd.DataFrame(p["curve"])
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=150)
    for q, col, lab in (("p90", GREEN, "High demand (P90)"), ("p50", BLUE, "Expected (P50)"),
                        ("p10", ORANGE, "Low demand (P10)")):
        ax.plot(c.commit_per_hour, c[f"savings_{q}"] / 1e3, color=col, lw=2, label=lab)
    ax.axvline(p["recommended_commit_per_hour"], color=INK, lw=1.2)
    ax.text(p["recommended_commit_per_hour"], ax.get_ylim()[1] * 0.97, "  Recommended\n  (after cleanup)",
            fontsize=8, color=INK, va="top")
    ax.axvline(p["sized_before_cleanup_per_hour"], color=MUTED, lw=1.2, ls=":")
    ax.text(p["sized_before_cleanup_per_hour"], ax.get_ylim()[1] * 0.6, "  Sized before\n  cleanup",
            fontsize=8, color=MUTED, va="top")
    ax.set_xlabel("Savings Plan commitment ($ per hour)", color=MUTED)
    _style(ax, "Annual savings by commitment level: the low-demand line is the risk", "$ thousands per year")
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    fig.tight_layout()
    fig.savefig(IMG / "commitment.png")
    plt.close(fig)


def chart_waste(f):
    g = f.groupby("Rule").agg(n=("FindingId", "size"), s=("MonthlySavings", "sum")).sort_values("s")
    labels = {"W01": "Idle instances", "W02": "Oversized instances", "W03": "Unattached volumes",
              "W04": "Old snapshots", "W05": "Non-prod running 24x7", "W06": "Previous-gen types"}
    fig, ax = plt.subplots(figsize=(10, 4), dpi=150)
    ax.barh([f"{labels[i]} ({int(r.n)})" for i, r in g.iterrows()], g.s / 1e3, color=BLUE)
    for y, v in enumerate(g.s / 1e3):
        ax.text(v, y, f"  ${v:,.1f}K" if v >= 1 else f"  ${v * 1e3:,.0f}", va="center", fontsize=8, color=INK)
    _style(ax, "Monthly savings found, by rule (count of findings)")
    ax.grid(axis="x", color="#e5e7eb"); ax.grid(axis="y", visible=False)
    ax.set_xlabel("$ thousands per month", color=MUTED)
    fig.tight_layout()
    fig.savefig(IMG / "waste.png")
    plt.close(fig)


def run():
    IMG.mkdir(parents=True, exist_ok=True)
    fc = forecast.run()
    cp = commitments.plan()
    f = waste.find_waste()
    f.to_csv(data.OUT / "findings.csv", index=False)
    res = {
        "as_of": str(data.AS_OF.date()),
        "allocation_last_month": allocate.allocate(str(data.AS_OF.to_period("M"))),
        "allocation_all": allocate.allocate(),
        "waste": {
            "by_rule": f.groupby("Rule").agg(findings=("FindingId", "size"),
                                            monthly_savings=("MonthlySavings", "sum")).round(2).to_dict("index"),
            "monthly_savings_deduped": waste.dedupe_savings(f),
            "grade": waste.grade(f),
        },
        "forecast": {k: v for k, v in fc.items() if k != "history"},
        "commitments": {k: v for k, v in cp.items() if k != "curve"},
        "logs": logs.scenario(),
    }
    (data.OUT / "results.json").write_text(json.dumps(res, indent=2, default=str))
    chart_forecast(fc)
    chart_commitment(cp)
    chart_waste(f)
    return res


if __name__ == "__main__":
    r = run()
    print("last month", r["allocation_last_month"]["total_cost"], "waste/mo", r["waste"]["monthly_savings_deduped"])
