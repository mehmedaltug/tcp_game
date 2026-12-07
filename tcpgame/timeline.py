"""
Packet timeline graph (like the segment exchange diagrams in the lecture slides).

Two vertical lines (A on the left, B on the right), time flows downwards, every
packet is a slanted arrow labelled with its four values.

  * draw_tk(...)    live drawing on a tkinter Canvas (used by the GUI)
  * export_png(...) the same picture with Matplotlib (for the report / demo)

Both work on the list of timeline dicts produced by Engine.timeline_dicts().
"""

from typing import List

ROW = 52          # vertical space per event (pixels)
TOP = 60
COLORS = {"A": "#1f6fd1", "B": "#16884a", "ERROR": "#d62728", "CANCEL": "#9a9a9a",
          "TIMEOUT": "#d62728", "RESULT": "#b8860b"}


def _label(e: dict) -> str:
    if e["kind"] == "PKT":
        p = e["pkt"]
        return "#%d  seq=%d  ack=%d  rwnd=%d  len=%d" % (e["n"], p["seq"], p["ack"], p["rwnd"], p["length"])
    return "#%d  %s" % (e["n"], e.get("text") or e["kind"])


def layout(entries: List[dict]):
    """Yield (row_index, entry) pairs; every entry gets its own row."""
    return list(enumerate(entries))


# ----------------------------------------------------------------- tkinter
def draw_tk(canvas, entries: List[dict], width: int, names=("A", "B")) -> None:
    canvas.delete("all")
    xa, xb = 90, max(width - 90, 300)
    height = TOP + ROW * (len(entries) + 1) + 40
    canvas.configure(scrollregion=(0, 0, width, height))
    for x, side, name in ((xa, "A", names[0]), (xb, "B", names[1])):
        canvas.create_text(x, 22, text=name, font=("Helvetica", 12, "bold"), fill=COLORS[side])
        canvas.create_line(x, 38, x, height - 10, width=3, fill="#555555")
    for i, e in layout(entries):
        y = TOP + i * ROW
        if e["kind"] in ("PKT", "ERROR"):
            frm = e["side"]
            x0, x1 = (xa, xb) if frm == "A" else (xb, xa)
            if e.get("cancelled"):
                col = COLORS["CANCEL"]
            elif e["kind"] == "ERROR":
                col = COLORS["ERROR"]
            else:
                col = COLORS[frm]
            dash = (6, 4) if (e["kind"] == "ERROR" or e.get("cancelled")) else None
            canvas.create_line(x0, y, x1, y + ROW * 0.8, arrow="last", width=2, fill=col,
                               dash=dash, arrowshape=(12, 14, 5))
            text = _label(e)
            if e.get("impossible"):
                text += "   [impossible]"
            if e.get("cancelled"):
                text += "   (cancelled)"
            canvas.create_text((x0 + x1) / 2, y + ROW * 0.4 - 12, text=text, fill=col,
                               font=("Helvetica", 10, "bold" if e["kind"] == "ERROR" else "normal"))
        elif e["kind"] == "TIMEOUT":
            x = xa if e["side"] == "A" else xb
            canvas.create_oval(x - 8, y - 8 + 20, x + 8, y + 8 + 20, outline=COLORS["TIMEOUT"], width=2)
            canvas.create_text(x + (60 if e["side"] == "A" else -60), y + 20,
                               text="#%d timeout -1" % e["n"], fill=COLORS["TIMEOUT"],
                               font=("Helvetica", 10, "bold"))
        else:   # RESULT banner
            canvas.create_rectangle(xa + 20, y + 6, xb - 20, y + ROW - 10, fill="#fff6d5",
                                    outline=COLORS["RESULT"])
            canvas.create_text((xa + xb) / 2, y + ROW / 2 - 2, text=e.get("text", ""),
                               fill="#6b4f00", font=("Helvetica", 9, "bold"), width=xb - xa - 50)


# -------------------------------------------------------------- matplotlib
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
    for i, e in layout(entries):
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
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    print(export_png(data["timeline"], sys.argv[2] if len(sys.argv) > 2 else "timeline.png"))
