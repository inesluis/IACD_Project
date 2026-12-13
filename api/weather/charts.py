"""Charts of the weather pipelines: the shared style and one function per chart.

    plot_day    tomorrow's forecast, hour by hour (plot_tomorrow.py)
    plot_check  forecast vs produced for one past day (forecast_check.py)

save_chart writes a figure to data/plots/.
"""

from pathlib import Path

import matplotlib.pyplot as plt

PLOT_DIR = Path("data") / "plots"

# Categorical slots 1 (forecast) and 2 (produced) of the palette; the pair is
# checked for colour blindness.
FORECAST_COLOR = "#2a78d6"
PRODUCED_COLOR = "#eb6834"
SURFACE = "#fcfcfb"
TEXT_PRIMARY = "#0b0b0b"
TEXT_SECONDARY = "#52514e"
GRID = "#e4e3df"

# Short Portuguese weekday names, Monday first (date.weekday()).
WEEKDAYS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def style_hourly_axes(ax, xlabel):
    """Axes for a chart of the 24 hours of a day: kWh from 0, recessive grid, no box."""
    ax.set_xlabel(xlabel, color=TEXT_SECONDARY)
    ax.set_ylabel("Energia (kWh)", color=TEXT_SECONDARY)
    ax.set_xticks(range(0, 24, 2))
    ax.set_xlim(-0.6, 23.6)
    ax.set_ylim(bottom=0)

    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(TEXT_SECONDARY)
    ax.tick_params(colors=TEXT_SECONDARY, length=0)


def save_chart(fig, filename):
    """Save ``fig`` as data/plots/<filename> and return the path."""
    PLOT_DIR.mkdir(parents=True, exist_ok=True)
    path = PLOT_DIR / filename
    fig.savefig(path, dpi=150)
    return path


def percent_difference(forecast_kwh, produced_kwh):
    """How far produced is from forecast, e.g. "-9%"; "n/a" with no forecast energy."""
    if forecast_kwh > 0:
        return f"{(produced_kwh - forecast_kwh) / forecast_kwh:+.0%}"
    return "n/a"


def plot_day(day, user_id, kwp):
    """Draw the hourly energy of one day and return the matplotlib figure."""
    date = day.index[0].date()
    total = day["energy_kwh"].sum()
    peak_time = day["energy_kwh"].idxmax()
    peak = day["energy_kwh"].max()

    fig, ax = plt.subplots(figsize=(10, 5), facecolor=SURFACE)
    ax.set_facecolor(SURFACE)

    ax.bar(day.index.hour, day["energy_kwh"], width=0.8, color=FORECAST_COLOR)

    fig.suptitle(
        f"Produção solar prevista — {user_id} ({kwp} kWp) — {date:%d/%m/%Y}",
        x=0.01, ha="left", color=TEXT_PRIMARY, fontsize=13,
    )
    ax.set_title(
        f"Total: {total:.1f} kWh  ·  Pico: {peak:.2f} kWh às {peak_time:%H}h",
        loc="left", color=TEXT_SECONDARY, fontsize=10,
    )
    style_hourly_axes(ax, "Hora (hora local)")
    fig.tight_layout()
    return fig


def plot_check(day, user_id, kwp, run_at, replay):
    """Draw forecast vs produced energy for one day and return the figure.

    day: 24 rows indexed by UTC time, columns forecast_kwh and produced_kwh.
    """
    date_ = day.index[0].date()
    lead = (date_ - run_at.date()).days
    forecast_total = day["forecast_kwh"].sum()
    produced_total = day["produced_kwh"].sum()
    hours = day.index.hour

    fig, ax = plt.subplots(figsize=(10, 5), facecolor=SURFACE)
    ax.set_facecolor(SURFACE)

    # Dashed vs solid, so the two lines differ by more than colour.
    ax.plot(hours, day["forecast_kwh"], color=FORECAST_COLOR, linewidth=2,
            linestyle="--", marker="o", markersize=4, label="Previsão")
    ax.plot(hours, day["produced_kwh"], color=PRODUCED_COLOR, linewidth=2,
            marker="o", markersize=4, label="Produzido")
    ax.legend(loc="upper left", frameon=False, labelcolor=TEXT_PRIMARY)

    days_word = "dia" if lead == 1 else "dias"
    replay_note = " (replay)" if replay else ""
    fig.suptitle(
        f"Previsão vs produzido — {user_id} ({kwp} kWp) — {date_:%d/%m/%Y}",
        x=0.01, ha="left", color=TEXT_PRIMARY, fontsize=13,
    )
    ax.set_title(
        f"Previsão de {WEEKDAYS[run_at.weekday()]} {run_at:%d/%m}, "
        f"{lead} {days_word} antes{replay_note}  ·  "
        f"Previsto: {forecast_total:.1f} kWh  ·  Produzido: {produced_total:.1f} kWh  ·  "
        f"Diferença: {percent_difference(forecast_total, produced_total)}",
        loc="left", color=TEXT_SECONDARY, fontsize=10,
    )
    style_hourly_axes(ax, "Hora (UTC)")
    fig.tight_layout()
    return fig
