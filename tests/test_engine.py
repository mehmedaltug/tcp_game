"""Unit tests for the game engine.  Run:  python -m unittest discover tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tcpgame.engine import Engine, Packet  # noqa: E402


def pkt(side, seq, ack, rwnd, ln):
    return {"kind": "PKT", "side": side, "seq": seq, "ack": ack, "rwnd": rwnd, "len": ln}


def err(side):
    return {"kind": "ERROR", "side": side}


class DocumentExample(unittest.TestCase):
    """The 10-packet example of the project document (dup ACKs + Go-Back-N)."""

    ROWS = [("A", 0, 0, 100, 10), ("B", 0, 10, 100, 20), ("A", 10, 20, 100, 10),
            ("B", 20, 10, 100, 5), ("A", 20, 25, 100, 10), ("B", 25, 10, 100, 5),
            ("A", 30, 30, 100, 10), ("B", 30, 10, 100, 5), ("A", 10, 35, 100, 10),
            ("B", 35, 20, 100, 5)]

    def test_all_valid_and_go_back(self):
        e = Engine("A")
        for row in self.ROWS:
            self.assertEqual(e.check_packet(row[0], Packet(*row[1:])), [], row)
            self.assertEqual(e.apply(pkt(*row)), [])
            self.assertIsNone(e.bad)
        # after packet 10 A must continue the go-back sweep with bytes 20-29
        self.assertEqual(e.state.sides["A"].snd_nxt, 20)
        self.assertEqual(e.score, {"A": 0, "B": 0})
        e.apply(pkt("A", 20, 40, 100, 10))
        self.assertIsNone(e.bad)

    def test_retransmit_not_earlier(self):
        e = Engine("A")
        for row in self.ROWS[:6]:          # only 2 duplicates so far
            e.apply(pkt(*row))
        self.assertTrue(e.check_packet("A", Packet(10, 30, 100, 10)))   # too early
        self.assertFalse(e.check_packet("A", Packet(30, 30, 100, 10)))  # new data is fine

    def test_retransmit_not_later(self):
        e = Engine("A")
        for row in self.ROWS[:8]:          # 3rd duplicate received
            e.apply(pkt(*row))
        self.assertTrue(e.check_packet("A", Packet(40, 35, 100, 10)))   # too late
        self.assertFalse(e.check_packet("A", Packet(10, 35, 100, 10)))

    def test_receiver_cannot_ack_out_of_order_strict(self):
        e = Engine("A", late_acks=False)
        for row in self.ROWS[:5]:
            e.apply(pkt(*row))
        # strict GBN: B lost 10-19, so after receiving 20-29 the ack must stay 10
        self.assertTrue(e.check_packet("B", Packet(25, 30, 100, 5)))
        self.assertFalse(e.check_packet("B", Packet(25, 10, 100, 5)))

    def test_late_arrival_may_be_acknowledged(self):
        """Lecture: 'it did not arrive, then I acted as if it arrived' is valid."""
        e = Engine("A")
        for row in self.ROWS[:5]:
            e.apply(pkt(*row))
        self.assertFalse(e.check_packet("B", Packet(25, 10, 100, 5)))   # still lost
        self.assertFalse(e.check_packet("B", Packet(25, 20, 100, 5)))   # 10-19 arrived late
        self.assertFalse(e.check_packet("B", Packet(25, 30, 100, 5)))   # everything arrived
        self.assertTrue(e.check_packet("B", Packet(25, 15, 100, 5)))    # middle of a packet
        self.assertTrue(e.check_packet("B", Packet(25, 40, 100, 5)))    # never sent
        e.apply(pkt("B", 25, 30, 100, 5))
        self.assertEqual(e.state.sides["A"].snd_nxt, 30)                # A continues with new data
        self.assertEqual(e.state.sides["A"].dup_acks, 0)


class Scoring(unittest.TestCase):
    def start(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, 100, 10))
        e.apply(pkt("B", 0, 10, 100, 20))
        return e

    def test_slide_scenario1(self):
        e = self.start()
        e.apply(pkt("A", 10, 20, 50, 10))       # rwnd 50 < 80 -> impossible
        self.assertIsNotNone(e.bad)
        msgs = e.apply(err("B"))
        self.assertEqual(e.score, {"A": 0, "B": 1})
        self.assertIn("Scenario 1", msgs[0])
        self.assertEqual(e.turn, "A")           # A sends again from the last valid state
        self.assertEqual(e.check_packet("A", Packet(10, 20, 80, 10)), [])

    def test_scenario2(self):
        e = self.start()
        e.apply(pkt("A", 10, 20, 50, 10))
        e.apply(pkt("B", 20, 20, 100, 10))      # B misses it
        e.apply(err("A"))
        self.assertEqual(e.score, {"A": 1, "B": 0})
        self.assertEqual(e.turn, "A")
        self.assertTrue(all(x.cancelled for x in e.timeline[2:4]))

    def test_scenario3(self):
        e = self.start()
        e.apply(pkt("A", 10, 20, 50, 10))
        e.apply(pkt("B", 20, 20, 100, 10))
        msgs = e.apply(pkt("A", 20, 30, 100, 10))
        self.assertIn("Scenario 3", msgs[0])
        self.assertEqual(e.score, {"A": -1, "B": -1})
        self.assertEqual(e.turn, "A")
        self.assertEqual(e.state.sides["A"].snd_nxt, 10)

    def test_wrong_error(self):
        e = self.start()
        msgs = e.apply(err("A"))
        self.assertIn("Wrong ERROR", msgs[0])
        self.assertEqual(e.score, {"A": -1, "B": 0})
        self.assertEqual(e.turn, "A")           # A must now send a proper packet

    def test_timeout(self):
        e = self.start()
        e.apply({"kind": "TIMEOUT", "side": "A"})
        self.assertEqual(e.score["A"], -1)


class FlowControl(unittest.TestCase):
    def test_rwnd_shrink_rule(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, 100, 10))
        self.assertTrue(e.check_packet("B", Packet(0, 10, 89, 5)))
        self.assertFalse(e.check_packet("B", Packet(0, 10, 90, 5)))
        self.assertTrue(e.check_packet("B", Packet(0, 10, 101, 5)))
        self.assertTrue(e.check_packet("B", Packet(0, 10, -1000, 5)))
        self.assertTrue(e.check_packet("B", Packet(0, 10, 100, 0)))

    def test_window_respected(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, 100, 60))
        e.apply(pkt("B", 0, 60, 40, 5))          # B: 100-60 = 40 is the minimum
        self.assertTrue(e.check_packet("A", Packet(60, 5, 100, 41)))   # 60+41 > 60+40
        self.assertFalse(e.check_packet("A", Packet(60, 5, 100, 40)))

    def test_zero_window(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, 100, 60))
        e.apply(pkt("B", 0, 60, 40, 5))
        e.apply(pkt("A", 60, 5, 100, 40))
        e.apply(pkt("B", 5, 100, 0, 5))          # B closes its window
        self.assertEqual(e.turn, "B")            # B must send again (A cannot send)
        self.assertTrue(e.duty)
        self.assertTrue(e.can_act("A"))          # A may still send ERROR / a packet
        # A sending data now is impossible
        self.assertTrue(e.check_packet("A", Packet(100, 10, 100, 1)))
        # timeout -> the side that advertised rwnd=0 is penalised and its
        # window-closing packet is taken back (lecture: "go back to before that packet")
        e.apply({"kind": "TIMEOUT", "side": e.turn})
        self.assertEqual(e.score, {"A": 0, "B": -1})
        self.assertTrue(e.timeline[3].cancelled)
        self.assertEqual((e.turn, e.duty), ("B", False))
        # B sends again from the state before its rwnd=0 packet, with an open window
        self.assertTrue(e.check_packet("B", Packet(10, 100, 50, 5)))
        self.assertEqual(e.check_packet("B", Packet(5, 100, 50, 5)), [])
        e.apply(pkt("B", 5, 100, 50, 5))
        self.assertEqual(e.turn, "A")
        self.assertFalse(e.duty)

    def test_sending_into_zero_window_is_caught(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, 100, 60))
        e.apply(pkt("B", 0, 60, 40, 5))
        e.apply(pkt("A", 60, 5, 100, 40))
        e.apply(pkt("B", 5, 100, 0, 5))
        e.apply(pkt("A", 100, 10, 100, 10))      # A ignores rwnd=0
        self.assertIsNotNone(e.bad)
        e.apply(err("B"))
        self.assertEqual(e.score, {"A": 0, "B": 1})
        self.assertEqual(e.turn, "B")            # back to: B must reopen the window


class TurnAndErrorMessages(unittest.TestCase):
    def test_error_messages_do_not_reveal_next_byte_to_send(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, 100, 10))
        e.apply(pkt("B", 0, 10, 100, 20))
        e.apply(pkt("A", 25, 20, 100, 10))       # impossible: skips data
        msgs = e.apply(err("B"))
        result_entries = [t for t in e.timeline if t.kind == "RESULT"]
        self.assertEqual(len(result_entries), 1)
        banner = result_entries[0].text.lower()
        self.assertNotIn("next byte to send", banner)
        self.assertNotIn("expected seq", banner)
        self.assertNotIn("next byte to send", msgs[0].lower())
        # detailed mode still retains exact expected values for --debug logs
        detailed = e.check_packet("A", Packet(25, 20, 100, 10), detailed=True)
        self.assertTrue(any("expected seq=10" in r for r in detailed))

    def test_turn_returns_to_sender_after_missed_impossible_skewed_seq(self):
        e = Engine("A")
        e.apply(pkt("A", 100, 100, 600, 100))    # impossible packet with huge seq
        self.assertEqual(e.turn, "B")
        e.apply(pkt("B", 31, 31, 31, 31))        # B misses it with positive rwnd
        # Must hand turn back to A so Scenario 2 / Scenario 3 can resolve
        self.assertEqual(e.turn, "A")
        self.assertFalse(e.duty)
        e.apply(err("A"))
        self.assertEqual(e.score, {"A": 1, "B": 0})
        self.assertEqual(e.turn, "A")

    def test_negative_rwnd_gives_turn_to_receiver(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, -50, 10))
        self.assertEqual(e.turn, "B")
        self.assertFalse(e.duty)

    def test_custom_max_rwnd(self):
        e = Engine("A", max_rwnd=250)
        self.assertEqual(e.state.sides["A"].adv_rwnd, 250)
        self.assertEqual(e.state.sides["B"].peer_rwnd, 250)
        self.assertEqual(e.check_packet("A", Packet(0, 0, 250, 150)), [])
        self.assertTrue(e.check_packet("A", Packet(0, 0, 251, 10)))
        e.apply(pkt("A", 0, 0, 250, 150))
        self.assertEqual(e.min_rwnd("B"), 100)
        self.assertEqual(e.check_packet("B", Packet(0, 150, 100, 10)), [])
        self.assertTrue(e.check_packet("B", Packet(0, 150, 99, 10)))


class WrongErrorWording(unittest.TestCase):
    def test_wrong_error_by_waiting_side_names_turn_holder(self):
        e = Engine("A")
        for ev in [pkt("A", 0, 0, 100, 60), pkt("B", 0, 60, 40, 5),
                   pkt("A", 60, 5, 100, 40), pkt("B", 5, 100, 0, 5)]:
            e.apply(ev)
        self.assertEqual((e.turn, e.duty), ("B", True))
        msgs = e.apply(err("A"))
        self.assertIn("B must still send", msgs[0])
        self.assertEqual(e.turn, "B")
        self.assertEqual(e.score, {"A": -1, "B": 0})

    def test_wrong_error_does_not_reveal_pending_impossible_packet(self):
        e = Engine("A")
        e.apply(pkt("A", 0, 0, 100, 10))
        e.apply(pkt("B", 0, 10, 100, 95))
        e.apply(pkt("A", 10, 5, 0, 5))           # impossible, A keeps the turn (window 0)
        msgs = e.apply(err("A"))                  # A reports itself before B answered
        self.assertNotIn("no impossible packet was sent", msgs[0])
        self.assertEqual(e.score, {"A": -1, "B": 0})
        self.assertIsNotNone(e.bad)               # B can still catch it
        e.apply(err("B"))
        self.assertEqual(e.score, {"A": -1, "B": 1})


if __name__ == "__main__":
    unittest.main()
