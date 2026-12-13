"""
TCP Game - start here.

    python main.py                      -> start window (choose server / client)
    python main.py server --mode two    -> server, two-player mode
    python main.py server --mode auto --open-client
                                        -> play against the machine (auto mode); the
                                           machine runs in the server program and your
                                           player window (client) opens by itself
    python main.py client --host 127.0.0.1
"""

import argparse

from tcpgame import net
from tcpgame.engine import MAX_RWND


def main():
    ap = argparse.ArgumentParser(description="TCP Game (Computer Networks term project)")
    ap.add_argument("role", nargs="?", choices=["server", "client"],
                    help="leave empty to get the start window")
    ap.add_argument("--host", default="127.0.0.1", help="server address (client only)")
    ap.add_argument("--port", type=int, default=net.DEFAULT_PORT)
    ap.add_argument("--mode", choices=["two", "auto"], default="two", help="server only")
    ap.add_argument("--first", choices=["A", "B"], default="A", help="who sends first (server only)")
    ap.add_argument("--time-limit", type=int, default=60, help="seconds, 0 = off (server only)")
    ap.add_argument("--max-rwnd", type=int, default=MAX_RWND,
                    help="initial/max receive window size (server only, default %d)" % MAX_RWND)
    ap.add_argument("--strict-gbn-acks", action="store_true",
                    help="do NOT allow acknowledging a packet that was earlier treated as lost "
                         "(by default a late arrival may be acknowledged, as in the lecture)")
    ap.add_argument("--machine-errors", action="store_true",
                    help="auto mode: machine sends impossible packets on purpose")
    ap.add_argument("--machine-pretend", action="store_true",
                    help="auto mode: machine may pretend that a packet was lost")
    ap.add_argument("--machine-len", type=int, default=10,
                    help="auto mode: bytes per machine packet (default 10)")
    ap.add_argument("--open-client", action="store_true",
                    help="auto mode: also open the human player's client window on this computer")
    ap.add_argument("--debug", action="store_true",
                    help="write the hidden validity checks to logs/checks_*.log")
    a = ap.parse_args()

    from tcpgame.gui import run
    if a.role is None:
        run(None, debug=a.debug)
    else:
        run(dict(role=a.role, host=a.host, port=a.port, mode=a.mode, first=a.first,
                 time_limit=a.time_limit, max_rwnd=a.max_rwnd, late_acks=not a.strict_gbn_acks, machine_errors=a.machine_errors,
                 machine_pretend=a.machine_pretend, machine_len=a.machine_len,
                 open_client=a.open_client), debug=a.debug)


if __name__ == "__main__":
    main()
