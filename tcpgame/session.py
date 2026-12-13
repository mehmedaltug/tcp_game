"""
Session = one running game on one program (server or client).

Connects the engine, the socket connection, the response timer and (in auto
mode) the machine player.  It has no GUI code, so it can be tested headless.

Ordering / agreement:
  * The server applies its own actions directly and sends them as numbered EVENTs.
  * The client never applies its own action directly: it sends an ACTION carrying
    `base` = number of events it has seen.  The server accepts it only if `base` is
    current and the client is allowed to act, then broadcasts it as an EVENT.
  * Both programs therefore apply exactly the same event list in the same order.
    Each EVENT also carries the server's score and a state fingerprint; the client
    compares them with its own engine (sync check).
  * The response timer (Rule 3) runs only on the server, which sends TIMEOUT as an
    ordinary numbered event, so the time penalty is also identical on both sides.
"""

import json
import os
import time
from typing import Callable, List, Optional

from .bot import Bot, BotConfig
from .engine import Engine, MAX_RWND, other
from .net import Connection

PROTOCOL_VERSION = 1


def describe(entry) -> str:
    """Human readable line for a timeline entry (used by log + GUI)."""
    if entry.kind == "PKT":
        p = entry.pkt
        s = "#%d  %s -> %s   seq=%d ack=%d rwnd=%d len=%d" % (
            entry.n, entry.side, other(entry.side), p["seq"], p["ack"], p["rwnd"], p["length"])
    elif entry.kind == "ERROR":
        s = "#%d  %s -> %s   %s" % (entry.n, entry.side, other(entry.side), entry.text or "ERROR")
    elif entry.kind == "TIMEOUT":
        s = "#%d  %s timed out (Rule 3)" % (entry.n, entry.side)
    else:
        s = "      == %s" % entry.text
    return s


class Session:
    def __init__(self, role: str, conn: Connection, mode: str = "two", first: str = "A",
                 time_limit: int = 60, max_rwnd: int = MAX_RWND, late_acks: bool = True, bot_cfg: Optional[BotConfig] = None,
                 log_dir: Optional[str] = "logs", bot_delay: float = 0.8, debug: bool = False):
        self.role = role                       # "server" or "client"
        self.side = "A" if role == "server" else "B"
        self.conn = conn
        self.mode = mode
        self.first = first
        self.time_limit = time_limit
        self.max_rwnd = max(1, int(max_rwnd))
        self.late_acks = bool(late_acks)
        self.bot_cfg = bot_cfg or BotConfig()
        self.bot_delay = bot_delay
        self.debug = debug
        self.engine: Optional[Engine] = Engine(first, max_rwnd=self.max_rwnd, late_acks=self.late_acks) if role == "server" else None
        self.bot = Bot("A", self.bot_cfg) if (role == "server" and mode == "auto") else None
        self.awaiting = False                  # client: action sent, waiting for answer
        self._action_seq = 0
        self._awaiting_id: Optional[int] = None
        self._shown = 0
        self.started = role == "server"
        self.closed = False
        self.deadline: Optional[float] = None
        self.last_event_at = time.monotonic()
        self.bot_ready_at = 0.0
        self.sync_ok = True
        # callbacks for the GUI
        self.on_event: Callable[[list, List[str]], None] = lambda entries, msgs: None
        self.on_info: Callable[[str], None] = lambda text: None
        self.on_start: Callable[[], None] = lambda: None
        # logs
        self.log_path = self.debug_path = None
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            self.log_path = os.path.join(log_dir, "game_%s_%s.log" % (self.role, stamp))
            self.debug_path = os.path.join(log_dir, "checks_%s_%s.log" % (self.role, stamp))
        if role == "server":
            self.conn.send({"type": "WELCOME", "version": PROTOCOL_VERSION, "mode": mode,
                            "first": first, "time_limit": time_limit, "max_rwnd": self.max_rwnd,
                            "late_acks": self.late_acks,
                            "server_side": "A", "client_side": "B", "bot": self._bot_info()})
            self._reset_timer()
        else:
            self.conn.send({"type": "HELLO", "version": PROTOCOL_VERSION})

    # ------------------------------------------------------------- utilities
    def _bot_info(self) -> dict:
        return {"enabled": self.bot is not None,
                "send_impossible": self.bot_cfg.send_impossible,
                "pretend_loss": self.bot_cfg.pretend_loss}

    def _log(self, lines: List[str]) -> None:
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as f:
                for ln in lines:
                    f.write(time.strftime("%H:%M:%S ") + ln + "\n")

    def _reset_timer(self) -> None:
        now = time.monotonic()
        self.last_event_at = now
        self.deadline = now + self.time_limit if self.time_limit > 0 else None
        self.bot_ready_at = now + self.bot_delay

    def time_left(self) -> Optional[float]:
        if self.time_limit <= 0 or not self.started or self.closed:
            return None
        return max(0.0, self.time_limit - (time.monotonic() - self.last_event_at))

    def can_act(self) -> bool:
        if self.engine is None or self.closed or self.awaiting:
            return False
        if self.bot is not None and self.side == "A":
            return False                       # the machine plays the server side
        return self.engine.can_act(self.side)

    # ------------------------------------------------------------- actions
    def act(self, ev: dict) -> Optional[str]:
        """Local human action. Returns an error string if refused."""
        if self.engine is None:
            return "The game has not started yet."
        if not self.can_act():
            return "It is not your turn."
        ev = dict(ev)
        ev["side"] = self.side
        if self.role == "server":
            self._commit(ev)
        else:
            self._action_seq += 1
            self._awaiting_id = self._action_seq
            self.awaiting = True
            self.conn.send({"type": "ACTION", "base": self.engine.event_count,
                            "action_id": self._awaiting_id, "ev": ev})
        return None

    def _commit(self, ev: dict, action_id: Optional[int] = None) -> None:
        """Server only: give the event its number, apply it, send it to the client."""
        msgs = self.engine.apply(ev)
        payload = {"type": "EVENT", "n": self.engine.event_count, "ev": ev,
                   "score": self.engine.score, "check": self.engine.checksum()}
        if action_id is not None:
            payload["action_id"] = action_id
        self.conn.send(payload)
        self._reset_timer()
        self._after_event(msgs)

    def _after_event(self, msgs: List[str]) -> None:
        entries = self._new_entries()
        self._log([describe(e) for e in entries] + ["   >> " + m for m in msgs])
        if self.debug and self.debug_path:
            with open(self.debug_path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.engine.debug_log) + "\n")
        self.on_event(entries, msgs)

    def _new_entries(self):
        new = self.engine.timeline[self._shown:]
        self._shown = len(self.engine.timeline)
        return new

    def set_time_limit(self, seconds: int) -> None:
        self.time_limit = max(0, int(seconds))
        if self.role == "server":
            self.conn.send({"type": "SETTINGS", "time_limit": self.time_limit, "bot": self._bot_info()})
            self._reset_timer()

    def set_bot_switches(self, send_impossible: bool, pretend_loss: bool) -> None:
        self.bot_cfg.send_impossible = send_impossible
        self.bot_cfg.pretend_loss = pretend_loss
        if self.role == "server":
            self.conn.send({"type": "SETTINGS", "time_limit": self.time_limit, "bot": self._bot_info()})

    # ------------------------------------------------------------- polling
    def poll(self) -> None:
        """Call regularly (GUI: every 50 ms). Handles network, timer and bot."""
        while True:
            try:
                msg = self.conn.inbox.get_nowait()
            except Exception:
                break
            self._handle(msg)
        if self.role == "server" and not self.closed:
            now = time.monotonic()
            if self.deadline is not None and now >= self.deadline:
                self._commit({"kind": "TIMEOUT", "side": self.engine.turn})
            elif self.bot is not None and now >= self.bot_ready_at:
                ev = self.bot.decide(self.engine)
                if ev is not None:
                    self._commit(ev)

    def _handle(self, msg: dict) -> None:
        t = msg.get("type")
        if t == "_CLOSED" or t == "BYE":
            if not self.closed:
                self.closed = True
                self.on_info("Connection closed (%s)." % msg.get("why", "the other player left"))
            return
        if self.role == "server":
            if t == "HELLO":
                self.on_info("Client connected.")
            elif t == "ACTION":
                ev = dict(msg.get("ev", {}))
                ev["side"] = "B"
                aid = msg.get("action_id")
                reject_extra = {"action_id": aid} if aid is not None else {}
                if msg.get("base") != self.engine.event_count:
                    self.conn.send({"type": "REJECT", "reason": "The other player acted first; "
                                    "your action was not applied.", **reject_extra})
                elif not self.engine.can_act("B") or ev.get("kind") not in ("PKT", "ERROR"):
                    self.conn.send({"type": "REJECT", "reason": "It is not your turn.", **reject_extra})
                elif ev.get("kind") == "PKT":
                    try:
                        for k in ("seq", "ack", "rwnd", "len"):
                            ev[k] = int(ev[k])
                    except (KeyError, TypeError, ValueError):
                        self.conn.send({"type": "REJECT", "reason": "Malformed packet fields.", **reject_extra})
                    else:
                        self._commit(ev, action_id=aid)
                else:
                    self._commit(ev, action_id=aid)
            return
        # ---- client
        if t == "WELCOME":
            self.mode = msg["mode"]
            self.first = msg["first"]
            self.time_limit = msg["time_limit"]
            self.max_rwnd = max(1, int(msg.get("max_rwnd", MAX_RWND)))
            self.late_acks = bool(msg.get("late_acks", True))
            self.engine = Engine(self.first, max_rwnd=self.max_rwnd, late_acks=self.late_acks)
            self.started = True
            self.last_event_at = time.monotonic()
            self.on_info("Connected. Mode: %s, first sender: %s, max rwnd: %d, time limit: %ss."
                         % ("auto (machine plays A)" if self.mode == "auto" else "two-player",
                            self.first, self.max_rwnd, self.time_limit))
            self.on_start()
        elif t == "EVENT":
            ev = msg["ev"]
            aid = msg.get("action_id")
            if aid is not None:
                if aid == self._awaiting_id:
                    self.awaiting = False
                    self._awaiting_id = None
            elif ev.get("side") == self.side and ev.get("kind") != "TIMEOUT":
                self.awaiting = False
                self._awaiting_id = None
            msgs = self.engine.apply(ev)
            self.last_event_at = time.monotonic()
            if msg.get("n") != self.engine.event_count or msg.get("check") != self.engine.checksum():
                self.sync_ok = False
                msgs.append("SYNC WARNING: this program's state differs from the server's "
                            "(server score %s)." % msg.get("score"))
            self._after_event(msgs)
        elif t == "REJECT":
            aid = msg.get("action_id")
            if aid is None or aid == self._awaiting_id:
                self.awaiting = False
                self._awaiting_id = None
            self.on_info(msg.get("reason", "Rejected."))
        elif t == "SETTINGS":
            self.time_limit = msg.get("time_limit", self.time_limit)
            self.last_event_at = time.monotonic()
            self.on_info("Settings changed by the server: time limit %ss." % self.time_limit)

    def close(self) -> None:
        try:
            self.conn.send({"type": "BYE"})
        finally:
            self.closed = True
            self.conn.close()

    def export_json(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"first": self.first, "max_rwnd": self.max_rwnd, "score": self.engine.score,
                       "timeline": self.engine.timeline_dicts()}, f, indent=2)
