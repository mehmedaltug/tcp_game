# TCP Game (Computer Networks term project)

Turn-based game on a simplified TCP-like protocol (seq, ack, rwnd, length),
client-server over a TCP socket, with a Pygame interface and a live packet
timeline graph. Python 3.8+.

## Install

    pip install -r requirements.txt        # Pygame UI (pygame-ce on Python 3.14+) + Matplotlib PNG export

## Run (two windows, same computer or two computers)

Two-player mode (human vs human):

    python main.py server --mode two          # player A, listens on port 5050
    python main.py client --host 127.0.0.1    # player B, connects

Auto mode (human vs machine; the machine plays A inside the server program).
One command, your player window opens by itself:

    python main.py server --mode auto --first B --open-client

From the start screen (`python main.py`): choose SERVER, VS MACHINE (AUTO), START GAME;
your player window opens automatically. To play from another computer instead, leave out
`--open-client` and run `python main.py client --host <server IP>` there.

Machine switches (off by default = demo setting): `--machine-errors` (sends impossible
packets on purpose) and `--machine-pretend` (pretends that packets were lost). They can
also be toggled live in the server window.

Other options: `--machine-len 10` (bytes per machine packet; 40 makes the rwnd demo shorter), `--port 5050`, `--first A|B` (who sends first), `--time-limit 60`
(seconds, 0 = off; adjustable from the server start menu, command line, or live in-game),
`--max-rwnd 100` (keep 100 for the demo), `--strict-gbn-acks` (turns late-arrival ACKs off, see
below), `--debug`
(writes hidden validity checks to `logs/checks_*.log`). `python main.py` with no
arguments opens the role and mode selection screen.

How to play: choose server or client on the start screen. The server sees its LAN
IP to share; the client enters the server IP in four octet boxes. Player B enters
their own seq, ack, and rwnd values, along with len, then presses Enter / "Send
packet" or presses "Send ERROR". The packet
exchange diagram updates in real time. "Save graph + log" writes PNG, JSON, and
text files under `logs/`.

## Rules in short (how the game judges a packet)

- Start: seq=0, ack=0, rwnd=100 on both sides. len must be at least 1, rwnd 0..100.
- seq must continue where the sender's last data ended. Going back is allowed only
  after 3 duplicate ACKs, to the first unacknowledged byte (Go-Back-N fast retransmit;
  there is no retransmission timeout). Data must fit in the peer's window.
- ack can never point into the middle of a packet or past data that was sent.
  Late arrival (on by default): a packet first treated as lost may later be acknowledged,
  as the lecture allows ("first it did not arrive, then I acted as if it arrived").
- rwnd may only shrink by the bytes just received.
- 3rd duplicate ACK: the sender must retransmit from the acked byte on its next packet.
- rwnd=0: the side that closed its window must send again (with an open window). If its
  time runs out it gets -1 and its window-closing packet is taken back; it sends again
  from the state before that packet.
- ERROR: Scenario 1 (catcher +1), Scenario 2 (sender reports own trap +1), Scenario 3
  (nobody noticed, both -1), wrong ERROR -1. After each scenario the game returns to the
  last valid state. Validity is never shown before a scenario ends.

## Tests and sample run

    python -m unittest discover tests      # engine + real socket tests
    python tools/sample_run.py             # game covering all 6 graded cases -> docs/

## Files

    main.py               start / command line options
    tcpgame/engine.py     protocol state, validity rules, scoring, rewind, turns
    tcpgame/bot.py        machine player (auto mode)
    tcpgame/net.py        sockets + JSON-lines message format
    tcpgame/session.py    event ordering (server), sync check, response timer
    tcpgame/gui.py        Pygame launcher, game interface, and live packet timeline
    tcpgame/timeline.py   Matplotlib PNG timeline graph export
    tests/                unit and network tests
    tools/sample_run.py   scripted game for the report

---

## Türkçe kısa kullanım

İki pencere aç: önce `python main.py server --mode two` (veya oto mod için
`--mode auto --first B`), sonra `python main.py client --host 127.0.0.1`.
Dört kutuya seq, ack, rwnd, len yaz, Enter'a bas ya da "Send ERROR" de.
Sunucu penceresinden süre limiti ve makinenin hata/kayıp davranışları açılıp
kapatılabilir. Testler: `python -m unittest discover tests`.
