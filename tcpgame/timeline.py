"""
Packet timeline graph export (like the segment exchange diagrams in the lecture slides).

Two vertical lines (A on the left, B on the right), time flows downwards, every
packet is a slanted arrow labelled with its four values.

`export_png(...)` renders the timeline list produced by `Engine.timeline_dicts()`
to a PNG file using Matplotlib (for the report / demo).
"""

from typing import List

COLORS = {"A": "#1f6fd1", "B": "#16884a", "ERROR": "#d62728", "CANCEL": "#9a9a9a",
          "TIMEOUT": "#d62728", "RESULT": "#b8860b"}


def _label(e: dict) -> str:
    if e["kind"] == "PKT":
        p = e["pkt"]
        return "#%d  seq=%d  ack=%d  rwnd=%d  len=%d" % (e["n"], p["seq"], p["ack"], p["rwnd"], p["length"])
    return "#%d  %s" % (e["n"], e.get("text") or e["kind"])


def export_png(entries: List[dict], path: str, names=("A (server)", "B (client)"),
               title: str = "TCP Game - packet timeline") -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n = max(len(entries), 1)
    fig_h = max(4, 0.55 * n + 1.5)
    fig, ax = plt.subplots(figsize=(10, fig_h))
    xa, xb = 0.0, 10.0
    ax.set_xlim(-2.0, 12.0)
    ax.set_ylim(n + 0.6, -1.2)
    ax.axis("off")
    ax.set_title(title, fontsize=12)
    for x, nm, side in ((xa, names[0], "A"), (xb, names[1], "B")):
        ax.plot([x, x], [-0.6, n + 0.5], color="#555555", lw=2.5)
        ax.text(x, -0.9, nm, ha="center", va="bottom", fontsize=11, fontweight="bold",
                color=COLORS[side])
    for i, e in enumerate(entries):
        y = i
        if e["kind"] in ("PKT", "ERROR"):
            frm = e["side"]
            x0, x1 = (xa, xb) if frm == "A" else (xb, xa)
            if e.get("cancelled"):
                col = COLORS["CANCEL"]
            elif e["kind"] == "ERROR":
                col = COLORS["ERROR"]
            else:
                col = COLORS[frm]
            ls = "--" if (e["kind"] == "ERROR" or e.get("cancelled")) else "-"
            ax.annotate("", xy=(x1, y + 0.8), xytext=(x0, y),
                        arrowprops=dict(arrowstyle="-|>", color=col, lw=1.6, linestyle=ls))
            text = _label(e)
            if e.get("impossible"):
                text += "  [impossible]"
            if e.get("cancelled"):
                text += "  (cancelled)"
            ax.text((x0 + x1) / 2, y + 0.4 - 0.12, text, ha="center", va="bottom", fontsize=8.5,
                    color=col, rotation=0,
                    bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85))
        elif e["kind"] == "TIMEOUT":
            x = xa if e["side"] == "A" else xb
            ax.plot([x], [y + 0.4], marker="o", ms=10, mfc="none", mec=COLORS["TIMEOUT"], mew=2)
            ax.text(x + (0.4 if e["side"] == "A" else -0.4), y + 0.4, "#%d timeout -1" % e["n"],
                    ha="left" if e["side"] == "A" else "right", va="center", fontsize=8.5,
                    color=COLORS["TIMEOUT"], fontweight="bold")
        else:
            ax.text((xa + xb) / 2, y + 0.4, e.get("text", ""), ha="center", va="center",
                    fontsize=8, color="#6b4f00", wrap=True,
                    bbox=dict(boxstyle="round,pad=0.3", fc="#fff6d5", ec=COLORS["RESULT"]))
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


if __name__ == "__main__":       # python -m tcpgame.timeline game.json out.png
    import json
    import sys
    with open(sys.argv[1], encoding="utf-8") as f:
        data = json.load(f)
    print(export_png(data["timeline"], sys.argv[2] if len(sys.argv) > 2 else "timeline.png"))
