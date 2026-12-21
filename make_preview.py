"""Headless preview of MinePlan V8.1: dashboard cards (real backend
values), bench design cross-section and CAD 2D plan. No GUI imports."""
import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch

import bench_design as bd
import dashboard_data as dd
import digitising as dg
import pit_design as pd
import planning_core as pc

BG, CARD, INK, MUTED, ACCENT = "#1e2430", "#2a3245", "#e6e9ef", "#9fb3d9", "#e8b34b"


def main(path="mineplan-v8-1-preview.png"):
    project = pc.sample_project()
    values = dd.dashboard_values(project)
    fig = Figure(figsize=(16, 9), facecolor=BG)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.05, 1.25], hspace=0.35, wspace=0.22)
    fig.suptitle("MinePlan Engineering Suite V8.1 preview "
                 "(dashboard values from planning_core backend)",
                 color=INK, fontsize=15, fontweight="bold")

    # Dashboard cards
    ax = fig.add_subplot(gs[0, :]); ax.set_axis_off(); ax.set_facecolor(BG)
    ax.set_xlim(0, 12); ax.set_ylim(0, 3.4)
    ax.text(0, 3.25, f"Project Dashboard — {project.name}   |   Design version: "
            "V8.1   |   Last saved: sample project", color=INK, fontsize=11)
    for i, (key, title, _u, _f) in enumerate(dd.CARDS):
        col, row = i % 6, 1 - i // 6
        x, y = col * 2.0 + 0.08, row * 1.35 + 0.15
        ax.add_patch(FancyBboxPatch((x, y), 1.84, 1.15,
                                    boxstyle="round,pad=0.04,rounding_size=0.12",
                                    facecolor=CARD, edgecolor="#3d4a66"))
        ax.text(x + 0.12, y + 0.88, title, color=MUTED, fontsize=7.5, va="top",
                wrap=True)
        ax.text(x + 0.12, y + 0.38, dd.format_card(key, values[key]),
                color=INK, fontsize=11, fontweight="bold", va="center")

    # Bench design cross-section
    axb = fig.add_subplot(gs[1, 0]); axb.set_facecolor(BG)
    for spine in axb.spines.values():
        spine.set_color(MUTED)
    axb.tick_params(colors=INK)
    axb.xaxis.label.set_color(INK); axb.yaxis.label.set_color(INK)
    axb.title.set_color(INK)
    design = bd.generate_bench_design(bd.BenchParams())
    bd.draw_bench_section(axb, design, dark=True)
    for text in axb.texts:
        text.set_color(INK)

    # CAD 2D plan: pit crest rings + a digitised polygon
    axc = fig.add_subplot(gs[1, 1]); axc.set_facecolor(BG)
    for spine in axc.spines.values():
        spine.set_color(MUTED)
    axc.tick_params(colors=INK)
    axc.xaxis.label.set_color(INK); axc.yaxis.label.set_color(INK)
    poly = dg.DigitisedString(name="STRING1", z=100.0, closed=True,
                              points=[(-160, -60), (-40, -95), (70, -70),
                                      (120, 30), (20, 85), (-110, 70)])
    dg.draw_digitising(axc, [poly])
    pit = pd.generate_design(pd.PitParams())
    for ring in pit.rings:
        pts = ring.points + ring.points[:1]
        axc.plot([p[0] for p in pts], [p[1] for p in pts], lw=0.9, alpha=0.75, color="#7fb2e5",
                 label=f"{ring.kind} B{ring.bench}" if ring.bench == 1 else None)
    axc.set_xlabel("Easting X (m)"); axc.set_ylabel("Northing Y (m)")
    axc.set_title("CAD workspace — 2D plan, digitised polygon over pit crest",
                  color=INK)
    axc.set_aspect("equal", adjustable="datalim")
    axc.grid(True, alpha=0.3)
    axc.legend(fontsize=7, loc="best")
    axc.xaxis.label.set_color(INK); axc.yaxis.label.set_color(INK)
    fig.savefig(path, facecolor=BG, dpi=110, bbox_inches="tight")
    print("wrote", path)


if __name__ == "__main__":
    main()
