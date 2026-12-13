"""End-to-end tests over a real localhost socket (no GUI)."""
import os
import queue
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tcpgame import net  # noqa: E402
from tcpgame.bot import BotConfig  # noqa: E402
from tcpgame.session import Session  # noqa: E402

PORT = 5099


def make_pair(mode="two", first="A", time_limit=0, max_rwnd=100, cfg=None, port=PORT, late_acks=True):
    srv = net.listen(port, "127.0.0.1")
    q = queue.Queue()
    net.accept_async(srv, q)
    cconn = net.connect("127.0.0.1", port)
    sconn, _ = q.get(timeout=5)
    srv.close()
    s = Session("server", sconn, mode=mode, first=first, time_limit=time_limit,
                max_rwnd=max_rwnd, bot_cfg=cfg or BotConfig(), log_dir=None, bot_delay=0.0,
                late_acks=late_acks)
    c = Session("client", cconn, log_dir=None)
    return s, c


def pump(*sessions, until=None, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        for x in sessions:
            x.poll()
        if until and until():
            return True
        time.sleep(0.01)
    return until() if until else True


def P(seq, ack, rwnd, ln):
    return {"kind": "PKT", "seq": seq, "ack": ack, "rwnd": rwnd, "len": ln}


class TwoPlayer(unittest.TestCase):
    def test_doc_example_and_scenarios(self):
        s, c = make_pair(port=PORT)
        pump(s, c, until=lambda: c.engine is not None)
        rows = [(s, P(0, 0, 100, 10)), (c, P(0, 10, 100, 20)), (s, P(10, 20, 100, 10)),
                (c, P(20, 10, 100, 5)), (s, P(20, 25, 100, 10)), (c, P(25, 10, 100, 5)),
                (s, P(30, 30, 100, 10)), (c, P(30, 10, 100, 5)), (s, P(10, 35, 100, 10)),
                (c, P(35, 20, 100, 5))]
        for who, ev in rows:
            n = s.engine.event_count
            self.assertIsNone(who.act(ev))
            pump(s, c, until=lambda: c.engine.event_count == n + 1 and not c.awaiting)
        self.assertEqual(s.engine.score, {"A": 0, "B": 0})
        # Scenario 2: A sends impossible packet (seq jumps), B misses, A reports
        for who, ev in [(s, P(25, 40, 100, 10)), (c, P(40, 30, 100, 5)), (s, {"kind": "ERROR"})]:
            n = s.engine.event_count
            self.assertIsNone(who.act(ev))
            pump(s, c, until=lambda: c.engine.event_count == n + 1 and not c.awaiting)
        self.assertEqual(s.engine.score, {"A": 1, "B": 0})
        self.assertEqual(c.engine.score, {"A": 1, "B": 0})
        self.assertTrue(c.sync_ok)
        # B tries to act when it is not its turn -> refused locally
        self.assertIsNotNone(c.act(P(40, 30, 100, 5)))
        s.close()
        c.close()

    def test_custom_max_rwnd_synced_to_client(self):
        s, c = make_pair(mode="auto", first="B", max_rwnd=250, port=PORT + 3)
        pump(s, c, until=lambda: c.engine is not None)
        self.assertEqual(c.max_rwnd, 250)
        self.assertEqual(c.engine.max_rwnd, 250)
        self.assertIsNone(c.act(P(0, 0, 250, 150)))
        pump(s, c, until=lambda: c.engine.event_count == 2)
        self.assertTrue(c.sync_ok)
        self.assertEqual(c.engine.timeline[1].pkt["rwnd"], 250)
        self.assertIsNone(c.engine.bad)
        s.close()
        c.close()


    def test_late_acks_setting_synced_to_client(self):
        for i, flag in enumerate((True, False)):
            s, c = make_pair(port=PORT + 4 + i, late_acks=flag)
            pump(s, c, until=lambda: c.engine is not None)
            self.assertEqual(c.engine.late_acks, flag)
            self.assertEqual(s.engine.late_acks, flag)
            s.close()
            c.close()


class AutoMode(unittest.TestCase):
    def test_machine_accepts_late_arrival_ack(self):
        """B first treats the machine's packet as lost, later acks it: no ERROR."""
        s, c = make_pair(mode="auto", first="A", port=PORT + 6)
        pump(s, c, until=lambda: c.engine is not None and c.engine.event_count == 1)
        first = c.engine.timeline[0].pkt
        end1 = first["seq"] + first["length"]
        self.assertIsNone(c.act(P(0, 0, 100, 5)))           # pretend it was lost
        pump(s, c, until=lambda: c.engine.event_count == 3)
        second = c.engine.timeline[2].pkt
        end2 = second["seq"] + second["length"]
        self.assertGreater(end2, end1)
        self.assertIsNone(c.act(P(5, end2, 100, 5)))        # now everything "arrived"
        pump(s, c, until=lambda: c.engine.event_count == 5)
        kinds = [e.kind for e in c.engine.timeline]
        self.assertNotIn("ERROR", kinds)
        self.assertEqual(c.engine.score, {"A": 0, "B": 0})
        self.assertIsNone(c.engine.bad)
        self.assertTrue(c.sync_ok)
        s.close()
        c.close()

    def test_machine_valid_and_catches(self):
        s, c = make_pair(mode="auto", first="B", port=PORT + 1)
        pump(s, c, until=lambda: c.engine is not None)
        # human (B) sends, machine (A) answers by itself
        self.assertIsNone(c.act(P(0, 0, 100, 10)))
        pump(s, c, until=lambda: c.engine.event_count == 2)
        a = c.engine.timeline[1]
        self.assertEqual((a.side, a.pkt["ack"]), ("A", 10))
        self.assertIsNone(c.engine.bad)
        # human sends an impossible packet -> machine must send ERROR (Scenario 1)
        self.assertIsNone(c.act(P(10, 10, -5, 10)))
        pump(s, c, until=lambda: c.engine.score["A"] == 1)
        self.assertEqual(c.engine.score, {"A": 1, "B": 0})
        # human sends a wrong ERROR
        self.assertIsNone(c.act({"kind": "ERROR"}))
        pump(s, c, until=lambda: c.engine.score["B"] == -1)
        self.assertEqual(s.engine.score, {"A": 1, "B": -1})
        self.assertTrue(c.sync_ok)
        s.close()
        c.close()

    def test_machine_zero_window_waits_and_timeout(self):
        s, c = make_pair(mode="auto", first="B", time_limit=1, port=PORT + 2)
        pump(s, c, until=lambda: c.engine is not None)
        c.act(P(0, 0, 100, 10))
        pump(s, c, until=lambda: c.engine.event_count == 2)      # machine: seq 0 ack 10 len 10
        # human acknowledges and closes its window? it received only 10 bytes -> min rwnd 90
        c.act(P(10, 10, 90, 10))
        pump(s, c, until=lambda: c.engine.event_count == 4)
        self.assertEqual(c.engine.score, {"A": 0, "B": 0})
        # let the 1 s timer expire on the human side
        pump(s, c, until=lambda: c.engine.score["B"] == -1, timeout=3)
        self.assertEqual(s.engine.score["B"], -1)
        s.close()
        c.close()


class RandomBotSelfPlay(unittest.TestCase):
    def test_two_bots_with_switches_on_never_desync(self):
        """Engine-level fuzz: two machines with all tricks on play 400 events."""
        from tcpgame.bot import Bot
        from tcpgame.engine import Engine
        cfg = BotConfig(send_impossible=True, pretend_loss=True, p_impossible=0.2, p_pretend=0.3)
        for seed in range(20):
            e1, e2 = Engine("A"), Engine("A")
            bots = {"A": Bot("A", cfg, seed), "B": Bot("B", cfg, seed + 100)}
            for _ in range(400):
                ev = bots["A"].decide(e1) or bots["B"].decide(e1)
                self.assertIsNotNone(ev, "deadlock at seed %d" % seed)
                e1.apply(ev)
                e2.apply(ev)
                self.assertEqual(e1.checksum(), e2.checksum())
            # machines never send a wrong ERROR and never miss: scores only go up
            self.assertGreaterEqual(min(e1.score.values()), 0)


if __name__ == "__main__":
    unittest.main()
