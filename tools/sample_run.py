"""
Sample game that covers all six graded cases (for the report and for demo practice).

    python tools/sample_run.py            -> writes docs/sample_run.txt and docs/sample_run.png

The same packets can be typed into the two GUI windows (two-player mode, A first)
to reproduce this run live.
"""
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from tcpgame.engine import Engine, Packet  # noqa: E402
from tcpgame.session import describe  # noqa: E402

# (case, side, values or ERROR/TIMEOUT, expected verdict, comment)
SCRIPT = [
    ("1 Normal exchange", "A", (0, 0, 100, 10), "valid", "A sends bytes 0-9"),
    ("1 Normal exchange", "B", (0, 10, 100, 20), "valid", "B acks 0-9, sends 0-19"),
    ("1 Normal exchange", "A", (10, 20, 100, 10), "valid", "A acks 0-19, sends 10-19"),
    ("2 Duplicate ACKs", "B", (20, 10, 100, 5), "valid", "B pretends 10-19 was lost (dup #1)"),
    ("2 Duplicate ACKs", "A", (20, 25, 100, 10), "valid", "A continues with new data"),
    ("2 Duplicate ACKs", "B", (25, 10, 100, 5), "valid", "out of order for B (dup #2)"),
    ("2 Duplicate ACKs", "A", (30, 30, 100, 10), "valid", "A continues with new data"),
    ("2 Duplicate ACKs", "B", (30, 10, 100, 5), "valid", "dup #3 -> A must go back now"),
    ("3 Go-Back-N", "A", (10, 35, 100, 10), "valid", "A retransmits 10-19"),
    ("3 Go-Back-N", "B", (35, 20, 100, 5), "valid", "B accepts, ack 20"),
    ("3 Go-Back-N", "A", (20, 40, 100, 10), "valid", "A resends 20-29 (Go-Back-N)"),
    ("3 Go-Back-N", "B", (40, 30, 100, 5), "valid", "ack 30"),
    ("3 Go-Back-N", "A", (30, 45, 100, 10), "valid", "A resends 30-39"),
    ("3 Go-Back-N", "B", (45, 40, 100, 5), "valid", "ack 40: everything recovered"),
    ("4 Flow control", "A", (40, 50, 100, 60), "valid", "A sends 60 bytes"),
    ("4 Flow control", "B", (50, 100, 40, 5), "valid", "B advertises a small window: 100-60 = 40"),
    ("4 Flow control", "A", (100, 55, 100, 40), "valid", "A fills the window exactly"),
    ("4 Flow control", "B", (55, 140, 0, 5), "valid", "B advertises rwnd = 0: B must send again"),
    ("4 Flow control", "B", "TIMEOUT", None, "B does not reopen in time: B -1, #18 taken back"),
    ("4 Flow control", "B", (55, 140, 50, 5), "valid", "B sends #18 again, window open (rwnd 50)"),
    ("4 Flow control", "A", (140, 60, 100, 10), "valid", "A may send again"),
    ("5 Declaring ERROR", "B", (60, 150, 30, 5), "impossible", "rwnd 30 < 50-10 = 40"),
    ("5 Declaring ERROR", "A", "ERROR", None, "Scenario 1: A catches it, A +1"),
    ("5 Declaring ERROR", "B", (60, 150, 90, 5), "valid", "B sends again from the last valid state"),
    ("5 Declaring ERROR", "A", "ERROR", None, "wrong ERROR: A -1, game continues"),
    ("5 Declaring ERROR", "A", (150, 65, 100, 10), "valid", "A sends a proper packet"),
    ("6 Missed error", "B", (75, 160, 100, 5), "impossible", "seq jumps: expected 65"),
    ("6 Missed error", "A", (160, 80, 100, 10), None, "A does not notice"),
    ("6 Missed error", "B", "ERROR", None, "Scenario 2: B reports its own trap, B +1"),
    ("6 Missed error", "B", (65, 160, 100, 5), "valid", "B sends again from the last valid state"),
    ("6 Missed error", "A", (170, 70, 100, 10), "impossible", "seq jumps: expected 160"),
    ("6 Missed error", "B", (70, 180, 100, 5), None, "B does not notice"),
    ("6 Missed error", "A", (180, 75, 100, 10), None, "A continues too: Scenario 3, both -1"),
    ("6 Missed error", "A", (160, 70, 100, 10), "valid", "A sends again from the last valid state"),
]


def main():
    e = Engine("A")
    out = ["TCP Game - sample run covering the six graded cases (two-player mode, A sends first)",
           "", "%-4s %-19s %-36s %s" % ("#", "case", "event", "note"), "-" * 100]
    for case, side, vals, expect, note in SCRIPT:
        if vals == "TIMEOUT":
            ev = {"kind": "TIMEOUT", "side": side}
        elif vals == "ERROR":
            ev = {"kind": "ERROR", "side": side}
        else:
            if expect is not None:
                verdict = "impossible" if e.check_packet(side, Packet(*vals)) else "valid"
                assert verdict == expect, (case, vals, verdict, e.check_packet(side, Packet(*vals)))
            ev = {"kind": "PKT", "side": side, "seq": vals[0], "ack": vals[1], "rwnd": vals[2], "len": vals[3]}
        before = len(e.timeline)
        msgs = e.apply(ev)
        for t in e.timeline[before:]:
            if t.kind != "RESULT":
                out.append("%-4s %-19s %-36s %s" % ("", case, describe(t).strip(), note))
        for m in msgs:
            out.append("     >> " + m)
    out += ["", "Final score: A %d : %d B" % (e.score["A"], e.score["B"])]
    docs = os.path.join(ROOT, "docs")
    os.makedirs(docs, exist_ok=True)
    with open(os.path.join(docs, "sample_run.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(out))
    try:
        from tcpgame.timeline import export_png
        export_png(e.timeline_dicts(), os.path.join(docs, "sample_run.png"),
                   title="TCP Game - sample run (all six graded cases)")
        print("graph -> docs/sample_run.png")
    except ImportError:
        print("matplotlib not installed: graph skipped")


if __name__ == "__main__":
    main()
