"""
Auto mode: the machine player.

The machine uses the same engine as the validity checker, so it always knows
whether the last packet was possible.  It
  * always catches an impossible packet from the human (sends ERROR),
  * reports its own impossible packet if the human missed it (Scenario 2),
  * otherwise builds a valid packet: seq = next byte (Go-Back-N aware),
    ack = all in-order data (or the old ack when it pretends a loss),
    rwnd within the Rule-1 limit, length within the human's window.
Two switches turn off the deliberate impossible packets and the pretending.
With both off the machine accepts everything and always sends valid packets
(this is the demo setting).
"""

import random
from dataclasses import dataclass
from typing import Optional

from .engine import Engine, Packet


@dataclass
class BotConfig:
    send_impossible: bool = False   # switch 1: deliberately send impossible packets
    pretend_loss: bool = False      # switch 2: pretend that a valid packet was lost
    p_impossible: float = 0.15
    p_pretend: float = 0.20
    data_len: int = 10              # bytes per machine packet


class Bot:
    def __init__(self, side: str, cfg: BotConfig, seed: Optional[int] = None):
        self.side = side
        self.cfg = cfg
        self.rng = random.Random(seed)

    def decide(self, eng: Engine) -> Optional[dict]:
        """Return the machine's next event, or None if it should wait."""
        me = self.side
        if not eng.can_act(me):
            return None
        b = eng.bad
        if b is not None:
            if b.sender != me:
                return {"kind": "ERROR", "side": me}          # always catch it
            if b.responded:
                return {"kind": "ERROR", "side": me}          # Scenario 2
        if eng.turn != me:
            return None      # the human closed its window: wait for it to reopen
        p = self.valid_packet(eng)
        if self.cfg.send_impossible and self.rng.random() < self.cfg.p_impossible:
            p = self.impossible_packet(eng, p)
        return {"kind": "PKT", "side": me, "seq": p.seq, "ack": p.ack,
                "rwnd": p.rwnd, "len": p.length}

    # ------------------------------------------------------------------
    def valid_packet(self, eng: Engine) -> Packet:
        me = self.side
        s = eng.state.sides[me]
        seq = s.snd_nxt
        opts = eng.ack_options(me)
        ack = opts[-1]                                        # accept all in-order data
        if self.cfg.pretend_loss and len(opts) > 1 and self.rng.random() < self.cfg.p_pretend:
            ack = opts[0]                                     # pretend the packet was lost
        lo = eng.min_rwnd(me)
        if eng.duty:                                          # I closed my window: reopen it
            rwnd = eng.max_rwnd
        elif self.cfg.send_impossible or self.cfg.pretend_loss:
            # "normal play": a slightly varying buffer, sometimes even a closed window
            r = self.rng.random()
            rwnd = eng.max_rwnd if r < 0.6 else (lo if r < 0.7 else self.rng.randint(lo, eng.max_rwnd))
        else:
            rwnd = eng.max_rwnd                               # application reads data at once
        usable = eng.usable_window(me)
        length = max(1, min(self.cfg.data_len, usable))
        return Packet(seq, ack, rwnd, length)

    def impossible_packet(self, eng: Engine, good: Packet) -> Packet:
        me = self.side
        tricks = [
            lambda p: Packet(p.seq + self.rng.randint(3, 15), p.ack, p.rwnd, p.length),
            lambda p: Packet(p.seq, p.ack + self.rng.randint(1, 15), p.rwnd, p.length),
            lambda p: Packet(p.seq, p.ack, -self.rng.randint(1, 100), p.length),
            lambda p: Packet(p.seq, p.ack, eng.max_rwnd + self.rng.randint(1, 100), p.length),
            lambda p: Packet(p.seq, p.ack, max(1, eng.min_rwnd(me) - self.rng.randint(1, 10)), p.length),
            lambda p: Packet(p.seq, p.ack, p.rwnd, 0),
            lambda p: Packet(p.seq, p.ack, p.rwnd, eng.usable_window(me) + self.rng.randint(1, 10)),
            lambda p: Packet(max(0, p.seq - self.rng.randint(1, 10)), p.ack, p.rwnd, p.length),
        ]
        for _ in range(30):
            cand = self.rng.choice(tricks)(good)
            if eng.check_packet(me, cand):
                return cand
        return Packet(good.seq + 7, good.ack, good.rwnd, good.length)
