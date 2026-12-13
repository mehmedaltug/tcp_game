"""Pygame interface for the TCP exchange game."""

import math
import os
import queue
import socket
import subprocess
import sys
import threading
import time

import pygame

from . import net
from .bot import BotConfig
from .engine import MAX_RWND
from .session import Session, describe
from .timeline import export_png

WIDTH, HEIGHT = 1440, 900
MIN_W, MIN_H = 1024, 680

# Palette
BG = (242, 240, 233)
PANEL = (255, 255, 252)
SURFACE = (246, 247, 243)
HEADER_BG = (241, 244, 239)
INK = (29, 40, 44)
MUTED = (102, 114, 117)
LINE = (212, 218, 213)
LINE_SOFT = (228, 232, 228)

TEAL = (12, 118, 110)
TEAL_DARK = (9, 96, 89)
TEAL_TINT = (232, 245, 243)
BLUE = (29, 104, 198)
BLUE_TINT = (234, 242, 252)
GREEN = (22, 134, 72)
GREEN_TINT = (232, 247, 238)
AMBER = (194, 118, 12)
RED = (192, 52, 46)
GOLD = (176, 128, 12)
GOLD_BG = (255, 248, 220)
GOLD_INK = (107, 79, 0)
SLATE = (88, 101, 106)
CANCEL = (146, 152, 150)


def _local_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def _clipboard_set(text):
    try:
        if hasattr(pygame.scrap, "put_text"):
            pygame.scrap.put_text(text)
            return True
        pygame.scrap.init()
        pygame.scrap.put(pygame.SCRAP_TEXT, text.encode("utf-8"))
        return True
    except Exception:
        return False


def _clipboard_get():
    try:
        if hasattr(pygame.scrap, "get_text"):
            return pygame.scrap.get_text() or ""
        pygame.scrap.init()
        raw = pygame.scrap.get(pygame.SCRAP_TEXT)
        return raw.decode("utf-8", "ignore").rstrip("\x00") if raw else ""
    except Exception:
        return ""


class PygameApp:
    def __init__(self, opts=None, debug=False):
        pygame.init()
        pygame.display.set_caption("TCP Game | Packet Exchange")
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.RESIZABLE)
        self.clock = pygame.time.Clock()

        fam = "segoeui,trebuchetms,arial"
        self.font = pygame.font.SysFont(fam, 16)
        self.font_bold = pygame.font.SysFont(fam, 16, bold=True)
        self.small = pygame.font.SysFont(fam, 13)
        self.small_bold = pygame.font.SysFont(fam, 13, bold=True)
        self.tiny = pygame.font.SysFont(fam, 12, bold=True)
        self.packet_font = pygame.font.SysFont(fam, 14, bold=True)
        self.result_font = pygame.font.SysFont(fam, 13, bold=True)
        self.bold = pygame.font.SysFont(fam, 19, bold=True)
        self.score_font = pygame.font.SysFont(fam, 30, bold=True)
        self.title_font = pygame.font.SysFont("georgia,serif", 32, bold=True)

        self.debug = debug
        self.local_ip = _local_ip()
        self.state = "launcher"
        self.role = "server"
        ip_parts = self.local_ip.split(".")
        self.host_octets = ip_parts if len(ip_parts) == 4 else ["127", "0", "0", "1"]
        self.port_text = str(net.DEFAULT_PORT)
        self.mode = "two"
        self.first = "A"
        self.limit_text = "60"
        self.max_rwnd_text = str(MAX_RWND)
        self.machine_len = "10"
        self.machine_errors = False
        self.machine_pretend = False
        self.late_acks = True

        self.fields = {}
        self.buttons = {}
        self.focus = None
        self.replace_on_input = False
        self.invalid_field = None

        self.status = "Choose a role, then start the game."
        self.feedback_text = ""
        self.feedback_color = MUTED
        self.save_feedback_until = 0.0
        self.toast_text = ""
        self.toast_color = GREEN
        self.toast_until = 0.0

        self.session = None
        self.listener = None
        self.accept_q = None
        self.connect_q = None

        self.packet_values = {"seq": "0", "ack": "0", "rwnd": str(MAX_RWND), "len": "0"}
        self.timeline_scroll = 0
        self.timeline_max_scroll = 0
        self.follow_latest = True
        self.log_lines = []
        self.log_scroll = 0
        self.log_max_scroll = 0
        self.log_rect = pygame.Rect(0, 0, 0, 0)
        self.diagram_rect = pygame.Rect(0, 0, 0, 0)

        if opts is not None:
            self.role = opts["role"]
            self.port_text = str(opts.get("port", net.DEFAULT_PORT))
            self.mode = opts.get("mode", "two")
            self.first = opts.get("first", "A")
            self.limit_text = str(opts.get("time_limit", 60))
            self.max_rwnd_text = str(opts.get("max_rwnd", MAX_RWND))
            self.machine_len = str(opts.get("machine_len", 10))
            self.machine_errors = opts.get("machine_errors", False)
            self.machine_pretend = opts.get("machine_pretend", False)
            self.late_acks = opts.get("late_acks", True)
            if "host" in opts and opts["host"]:
                parts = str(opts["host"]).split(".")
                if len(parts) == 4:
                    self.host_octets = parts
            self._start(opts)

    # ------------------------------------------------------------------ loop
    def run(self):
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.VIDEORESIZE:
                    nw = max(MIN_W, event.w)
                    nh = max(MIN_H, event.h)
                    self.screen = pygame.display.set_mode((nw, nh), pygame.RESIZABLE)
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    if event.button == 1:
                        self._mouse_down(event.pos)
                    elif event.button == 4:
                        self._wheel(-3, event.pos)
                    elif event.button == 5:
                        self._wheel(3, event.pos)
                elif event.type == pygame.MOUSEWHEEL:
                    self._wheel(-event.y * 3, pygame.mouse.get_pos())
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        if self.focus is not None:
                            self.focus = None
                            self.replace_on_input = False
                        elif self.state == "launcher":
                            running = False
                    else:
                        self._key_down(event)
            self._update()
            self._draw()
            pygame.display.flip()
            self.clock.tick(60)
        self._close(silent=True)
        pygame.quit()

    # ------------------------------------------------------------ primitives
    def _text(self, text, x, y, color=INK, font=None, center=False, right=False, midleft=False, midright=False):
        surf = (font or self.font).render(str(text), True, color)
        rect = surf.get_rect()
        if center:
            rect.center = (x, y)
        elif midleft:
            rect.midleft = (x, y)
        elif midright:
            rect.midright = (x, y)
        elif right:
            rect.topright = (x, y)
        else:
            rect.topleft = (x, y)
        self.screen.blit(surf, rect)
        return rect

    def _panel(self, rect, color=PANEL, border=LINE, radius=10, border_width=1):
        pygame.draw.rect(self.screen, color, rect, border_radius=radius)
        if border and border_width > 0:
            pygame.draw.rect(self.screen, border, rect, border_width, border_radius=radius)

    def _pill(self, text, x, y, bg, fg, right=False, font=None):
        f = font or self.tiny
        surf = f.render(str(text), True, fg)
        pad_x, pad_y = 9, 4
        w = surf.get_width() + pad_x * 2
        h = surf.get_height() + pad_y * 2
        rect = pygame.Rect(x - w if right else x, y, w, h)
        pygame.draw.rect(self.screen, bg, rect, border_radius=h // 2)
        self.screen.blit(surf, surf.get_rect(center=rect.center))
        return rect

    def _button(self, key, label, rect, action, selected=False, disabled=False,
                accent=False, success=False, danger=False, warning=False):
        rect = pygame.Rect(rect)
        hover = (not disabled) and rect.collidepoint(pygame.mouse.get_pos())
        if disabled:
            fill, border, fg = (232, 234, 230), LINE_SOFT, (152, 160, 162)
        elif success:
            fill, border, fg = GREEN, GREEN, PANEL
        elif danger:
            fill = (172, 42, 37) if hover else RED
            border, fg = fill, PANEL
        elif warning:
            fill = (176, 106, 10) if hover else AMBER
            border, fg = fill, PANEL
        elif accent:
            fill = TEAL_DARK if hover else TEAL
            border, fg = fill, PANEL
        elif selected:
            fill = (44, 58, 64) if hover else INK
            border, fg = fill, PANEL
        else:
            fill = (242, 245, 243) if hover else PANEL
            border, fg = (178, 188, 184) if hover else LINE, INK

        pygame.draw.rect(self.screen, fill, rect, border_radius=7)
        pygame.draw.rect(self.screen, border, rect, 1, border_radius=7)
        self._text(label, rect.centerx, rect.centery, fg, self.small_bold, center=True)
        if not disabled:
            self.buttons[key] = (rect, action)

    def _field(self, key, label, rect, value, focused=False, dimmed=False, invalid=False, label_gap=20):
        rect = pygame.Rect(rect)
        if label:
            lbl_col = RED if invalid else (TEAL if focused else MUTED)
            self._text(label, rect.x + 2, rect.y - label_gap, lbl_col, self.small_bold)
        fill = (245, 246, 242) if dimmed and not focused else PANEL
        if invalid:
            border, bw = RED, 2
        elif focused:
            border, bw = TEAL, 2
        else:
            border, bw = LINE, 1
        pygame.draw.rect(self.screen, fill, rect, border_radius=6)
        pygame.draw.rect(self.screen, border, rect, bw, border_radius=6)
        txt_col = MUTED if dimmed and not focused else INK
        txt_rect = self._text(value, rect.centerx, rect.centery, txt_col, self.font_bold, center=True)
        if focused and int(time.monotonic() * 2) % 2 == 0:
            cx = (txt_rect.right + 2) if value else rect.centerx
            cx = min(cx, rect.right - 6)
            pygame.draw.line(self.screen, TEAL, (cx, rect.y + 8), (cx, rect.bottom - 8), 2)
        self.fields[key] = (rect, value)

    def _wrap_lines(self, text, font, max_width, max_lines=None):
        lines = []
        current = ""
        words = str(text).split()
        if not words:
            return [""]
        for word in words:
            candidate = (current + " " + word).strip()
            if font.size(candidate)[0] <= max_width:
                current = candidate
            elif max_lines is None or len(lines) < max_lines - 1:
                if current:
                    lines.append(current)
                # Break an extra-long single token if needed
                if font.size(word)[0] <= max_width:
                    current = word
                else:
                    chunk = ""
                    for ch in word:
                        if font.size(chunk + ch)[0] <= max_width:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    current = chunk
            else:
                current = (current + " " + word).strip()
                while current and font.size(current + "...")[0] > max_width:
                    current = current[:-1]
                lines.append(current.rstrip() + "...")
                return lines
        if current:
            lines.append(current)
        return lines if max_lines is None else lines[:max_lines]

    # -------------------------------------------------------------- launcher
    def _draw_launcher(self):
        w, h = self.screen.get_size()
        self.screen.fill(BG)
        self._text("TCP Game", 68, 28, INK, self.title_font)
        self._text("Turn-based simplified TCP exchange with live packet timeline", 70, 72, MUTED, self.font)

        panel_w = min(780, w - 136)
        panel_h = min(650, max(540, h - 144))
        panel = pygame.Rect(68, 108, panel_w, panel_h)
        self._panel(panel)

        x = panel.x + 28
        y = panel.y + 22

        self._text("Choose your role", x, y, INK, self.bold)
        y += 32
        self._button("role_server", "SERVER  /  Player A", (x, y, 224, 40),
                     lambda: self._set_role("server"), selected=self.role == "server")
        self._button("role_client", "CLIENT  /  Player B", (x + 236, y, 224, 40),
                     lambda: self._set_role("client"), selected=self.role == "client")
        y += 58

        if self.role == "server":
            self._text("Your server address", x, y, INK, self.bold)
            y += 30
            self._text("LAN address", x, y + 5, MUTED, self.small_bold)
            addr_rect = self._text("%s : %s" % (self.local_ip, self.port_text), x + 102, y + 1, TEAL, self.bold)
            self._button("copy_ip", "COPY IP", (addr_rect.right + 16, y - 2, 86, 30),
                         self._copy_local_ip)
            y += 32
            self._text("Share this address with the client on your network. On this computer, use 127.0.0.1.",
                       x, y, MUTED, self.small)
            y += 34
        else:
            self._text("Server IP address", x, y, INK, self.bold)
            self._text("Your IP: %s" % self.local_ip, panel.right - 126, y + 4, TEAL, self.small_bold, right=True)
            self._button("copy_client_ip", "COPY IP", (panel.right - 114, y - 2, 86, 28),
                         self._copy_local_ip)
            y += 44
            labels = ("1st", "2nd", "3rd", "4th")
            for i, octet in enumerate(self.host_octets):
                bx = x + i * 88
                self._field("ip%d" % i, labels[i], (bx, y, 68, 38), octet,
                            focused=self.focus == "ip%d" % i)
                if i < 3:
                    self._text(".", bx + 77, y + 19, MUTED, self.bold, center=True)
            qx = x + 4 * 88 + 2
            self._button("paste_ip", "PASTE IP", (qx, y, 86, 38), self._paste_ip)
            self._button("use_my_ip", "MY IP", (qx + 94, y, 72, 38), self._fill_my_ip)
            self._button("use_localhost", "127.0.0.1", (qx + 174, y, 86, 38), self._fill_localhost)
            y += 46
            self._text("Pre-filled with your client IP. Enter 0-255, Tab across boxes, or Ctrl+V to paste.",
                       x, y, MUTED, self.small)
            y += 28

        self._text("Port", x, y + 9, MUTED, self.small_bold)
        self._field("port", "", (x + 70, y, 112, 38), self.port_text, focused=self.focus == "port")
        y += 54

        self._text("Game setup", x, y, INK, self.bold)
        y += 30
        server = self.role == "server"
        self._button("mode_two", "TWO PLAYERS", (x, y, 168, 38), lambda: self._set_mode("two"),
                     selected=self.mode == "two", disabled=not server)
        self._button("mode_auto", "VS MACHINE (AUTO)", (x + 180, y, 190, 38),
                     lambda: self._set_mode("auto"), selected=self.mode == "auto", disabled=not server)
        y += 50

        self._text("First sender", x, y + 8, MUTED, self.small_bold)
        self._button("first", "Player %s  (switch)" % self.first, (x + 92, y, 152, 36),
                     self._toggle_first, disabled=not server)
        if server:
            self._text("Time limit (s)", x + 262, y + 8, MUTED, self.small_bold)
            self._field("limit", "", (x + 362, y, 76, 36), self.limit_text, focused=self.focus == "limit")
            self._text("Max rwnd", x + 458, y + 8, MUTED, self.small_bold)
            self._field("max_rwnd", "", (x + 536, y, 88, 36), self.max_rwnd_text,
                        focused=self.focus == "max_rwnd")
        y += 48
        if server:
            self._button("late_acks", "Late-arrival ACKs: %s" % ("ON" if self.late_acks else "OFF (strict GBN)"),
                         (x, y, 260, 36), lambda: self._toggle("late_acks"), selected=self.late_acks)
            self._text("ON: a packet first treated as lost may be acknowledged later.",
                       x + 274, y + 10, MUTED, self.small)
            y += 48

        if server and self.mode == "auto":
            self._button("machine_errors", "Impossible packets: %s" % ("ON" if self.machine_errors else "OFF"),
                         (x, y, 224, 36), lambda: self._toggle("machine_errors"),
                         selected=self.machine_errors)
            self._button("machine_pretend", "Pretend loss: %s" % ("ON" if self.machine_pretend else "OFF"),
                         (x + 236, y, 192, 36), lambda: self._toggle("machine_pretend"),
                         selected=self.machine_pretend)
            self._text("Machine len", x + 446, y + 8, MUTED, self.small_bold)
            self._field("machine_len", "", (x + 536, y, 88, 36), self.machine_len,
                        focused=self.focus == "machine_len")

        btn_y = max(y + 48, panel.bottom - 66)
        self._button("start", "START GAME", (x, btn_y, 210, 44), self._start_from_form, accent=True)
        self._text(self.status, x + 228, btn_y + 13, MUTED, self.small)
        self._text("The packet exchange diagram updates live as soon as the server confirms each event.",
                   70, min(panel.bottom + 14, h - 24), MUTED, self.small)

    # ------------------------------------------------------------ game screen
    def _own_last_packet_text(self):
        if not self.session or not self.session.engine:
            return "Our last: —"
        me = self.session.side
        for entry in reversed(self.session.engine.timeline):
            if entry.kind == "PKT" and entry.side == me and not entry.cancelled:
                p = entry.pkt
                return "Our last (#%d): seq=%d  ack=%d  rwnd=%d  len=%d" % (
                    entry.n, p["seq"], p["ack"], p["rwnd"], p["length"])
        return "Our last: no packet sent yet"

    def _peer_last_ack_text(self):
        if not self.session or not self.session.engine:
            return "Peer last ACK: —"
        peer = "B" if self.session.side == "A" else "A"
        for entry in reversed(self.session.engine.timeline):
            if entry.kind == "PKT" and entry.side == peer and not entry.cancelled:
                p = entry.pkt
                return "Last ACK from %s (#%d): ack=%d" % (peer, entry.n, p["ack"])
        return "Last ACK from %s: none yet" % peer

    def _turn_banner_info(self):
        """Return (bg_color, headline, subtitle, clock_label, is_my_turn)."""
        s = self.session
        if not s or not s.engine:
            return SLATE, "CONNECTING...", "Waiting for server handshake...", "CLOCK", False
        if s.closed:
            return RED, "CONNECTION CLOSED", "Session ended. You may still save the graph.", "STOPPED", False
        if s.awaiting:
            return SLATE, "CONFIRMING...", "Waiting for server to confirm your action.", "CLOCK", False

        turn = s.engine.turn
        duty = s.engine.duty
        is_auto = s.mode == "auto"

        # Server in auto mode watches the machine play A
        if self.role == "server" and is_auto:
            if turn == "A":
                sub = "Machine must reopen closed window." if duty else "Machine (Player A) is deciding..."
                return BLUE, "MACHINE'S TURN (A)", sub, "A CLOCK", False
            sub = "Human must reopen closed window." if duty else "Waiting for Client (Player B)..."
            return SLATE, "PLAYER B'S TURN", sub, "B CLOCK", False

        if turn == s.side:
            if duty:
                return (AMBER, "YOUR TURN · REOPEN",
                        "Window closed (rwnd=0); send a packet to reopen.", "YOUR CLOCK", True)
            return (TEAL, "YOUR TURN",
                    "Enter seq, ack, rwnd, len to send, or report ERROR.", "YOUR CLOCK", True)

        peer_name = "MACHINE (A)" if (is_auto and turn == "A") else ("PLAYER %s" % turn)
        if duty:
            return (AMBER, "%s · WINDOW CLOSED" % peer_name,
                    "%s must reopen rwnd (or report ERROR)." % peer_name.title(),
                    "%s CLOCK" % turn, False)
        sub = "Machine is thinking..." if (is_auto and turn == "A") else ("Waiting for Player %s..." % turn)
        return SLATE, "%s'S TURN" % peer_name, sub, "%s CLOCK" % turn, False

    def _draw_waiting_game(self, left, right):
        y = left.y + 84
        heading = "Waiting for Client (Player B)" if self.role == "server" else "Connecting to Server..."
        self._text(heading, left.x + 20, y, INK, self.bold)
        y += 34
        for line in self._wrap_lines(self.status, self.small, left.w - 40, 3):
            self._text(line, left.x + 20, y, MUTED, self.small)
            y += 20

        if self.role == "server":
            info_box = pygame.Rect(left.x + 20, y + 14, left.w - 40, 92)
            self._panel(info_box, TEAL_TINT, TEAL, radius=8)
            self._text("SERVER LISTENING ON", info_box.x + 14, info_box.y + 12, TEAL, self.tiny)
            self._text("%s : %s" % (self.local_ip, self.port_text),
                       info_box.x + 14, info_box.y + 32, INK, self.bold)
            self._button("copy_wait_ip", "COPY IP", (info_box.right - 92, info_box.y + 14, 78, 28),
                         self._copy_local_ip)
            self._text("Localhost: 127.0.0.1 : %s   ·   Max rwnd: %s" % (self.port_text, self.max_rwnd_text),
                       info_box.x + 14, info_box.y + 62, MUTED, self.small)

        self._button("back", "CANCEL", (left.x + 20, left.bottom - 56, 110, 38), self._close)

        self._text("PACKET EXCHANGE", right.x + 24, right.y + 18, INK, self.bold)
        self._text("Packet arrows will appear here live once connected.",
                   right.x + 24, right.y + 50, MUTED, self.font)

    def _draw_game(self):
        w, h = self.screen.get_size()
        self.screen.fill(BG)

        margin = 18
        gap = 16
        left_w = max(388, min(448, int(w * 0.31)))
        left = pygame.Rect(margin, margin, left_w, h - 2 * margin)
        right = pygame.Rect(left.right + gap, margin, w - left.right - gap - margin, h - 2 * margin)

        self._panel(left)
        self._panel(right)

        # ---- Top bar inside left panel
        y = left.y + 16
        self._text("TCP Game", left.x + 18, y, INK, self.bold)
        role_bg, role_fg = (BLUE_TINT, BLUE) if self.role == "server" else (GREEN_TINT, GREEN)
        role_lbl = "SERVER · A" if self.role == "server" else "CLIENT · B"
        mode_lbl = "AUTO" if (self.session and self.session.mode == "auto") or (not self.session and self.mode == "auto") else "2-PLAYER"
        p1 = self._pill(mode_lbl, left.right - 18, y + 2, SURFACE, MUTED, right=True)
        self._pill(role_lbl, p1.left - 6, y + 2, role_bg, role_fg, right=True)

        if not self.session or not self.session.engine:
            self._draw_waiting_game(left, right)
            return

        eng = self.session.engine
        y += 38

        # ---- Scoreboard card (highlights active turn side)
        score_rect = pygame.Rect(left.x + 16, y, left.w - 32, 70)
        self._panel(score_rect, SURFACE, LINE_SOFT, radius=9)
        half_w = (score_rect.w - 18) // 2
        box_a = pygame.Rect(score_rect.x + 6, score_rect.y + 6, half_w, score_rect.h - 12)
        box_b = pygame.Rect(score_rect.right - half_w - 6, score_rect.y + 6, half_w, score_rect.h - 12)

        a_active = (not self.session.closed) and eng.turn == "A"
        b_active = (not self.session.closed) and eng.turn == "B"
        self._panel(box_a, BLUE_TINT if a_active else PANEL, BLUE if a_active else LINE_SOFT,
                    radius=7, border_width=2 if a_active else 1)
        self._panel(box_b, GREEN_TINT if b_active else PANEL, GREEN if b_active else LINE_SOFT,
                    radius=7, border_width=2 if b_active else 1)

        a_name = "A · MACHINE" if self.session.mode == "auto" else "A · SERVER"
        self._text(a_name, box_a.x + 10, box_a.y + 6, BLUE, self.tiny)
        self._text(str(eng.score["A"]), box_a.x + 10, box_a.y + 20, INK, self.score_font)
        if a_active:
            self._pill("TURN", box_a.right - 8, box_a.y + 6, BLUE, PANEL, right=True)

        self._text("B · CLIENT", box_b.x + 10, box_b.y + 6, GREEN, self.tiny)
        self._text(str(eng.score["B"]), box_b.x + 10, box_b.y + 20, INK, self.score_font)
        if b_active:
            self._pill("TURN", box_b.right - 8, box_b.y + 6, GREEN, PANEL, right=True)

        y = score_rect.bottom + 10

        # ---- Turn + Timer banner
        bg_col, headline, subtitle, clock_lbl, is_my_turn = self._turn_banner_info()
        left_time = self.session.time_left()
        banner = pygame.Rect(left.x + 16, y, left.w - 32, 66)
        pygame.draw.rect(self.screen, bg_col, banner, border_radius=9)

        # Right-side clock box
        clock_box = pygame.Rect(banner.right - 92, banner.y + 7, 84, banner.h - 14)
        if self.session.closed:
            clock_bg = (140, 42, 38)
            timer_str = "--"
        elif left_time is None:
            clock_bg = (max(0, bg_col[0] - 18), max(0, bg_col[1] - 18), max(0, bg_col[2] - 18))
            timer_str = "OFF"
        elif left_time <= 10:
            clock_bg = RED
            timer_str = "%d s" % int(left_time + 0.999)
        elif left_time <= 15 and is_my_turn:
            clock_bg = AMBER
            timer_str = "%d s" % int(left_time + 0.999)
        else:
            clock_bg = (max(0, bg_col[0] - 18), max(0, bg_col[1] - 18), max(0, bg_col[2] - 18))
            timer_str = "%d s" % int(left_time + 0.999)

        pygame.draw.rect(self.screen, clock_bg, clock_box, border_radius=6)
        self._text(clock_lbl, clock_box.centerx, clock_box.y + 11, (230, 238, 236), self.tiny, center=True)
        self._text(timer_str, clock_box.centerx, clock_box.y + 33, PANEL, self.bold, center=True)

        text_max_w = clock_box.left - banner.x - 24
        hl_lines = self._wrap_lines(headline, self.font_bold, text_max_w, 1)
        sub_lines = self._wrap_lines(subtitle, self.small, text_max_w, 2)
        self._text(hl_lines[0], banner.x + 14, banner.y + 9, PANEL, self.font_bold)
        for idx, sline in enumerate(sub_lines):
            self._text(sline, banner.x + 14, banner.y + 31 + idx * 15, (236, 243, 241), self.small)

        y = banner.bottom + 10

        # ---- Telemetry strip (Rule-2 safe: non-cancelled own packet + peer's last ACK)
        tx_rect = pygame.Rect(left.x + 16, y, left.w - 32, 54)
        self._panel(tx_rect, SURFACE, LINE_SOFT, radius=7)
        own_line = self._wrap_lines(self._own_last_packet_text(), self.small_bold, tx_rect.w - 20, 1)[0]
        ack_line = self._wrap_lines(self._peer_last_ack_text(), self.small_bold, tx_rect.w - 20, 1)[0]
        peer_col = GREEN if self.session.side == "A" else BLUE
        self._text(own_line, tx_rect.x + 10, tx_rect.y + 8, INK, self.small_bold)
        self._text(ack_line, tx_rect.x + 10, tx_rect.y + 29, peer_col, self.small_bold)
        y = tx_rect.bottom + 10

        # ---- Action panel (Human input form OR Auto-mode machine panel)
        if self.role == "server" and self.session.mode == "auto":
            ctrl_rect = pygame.Rect(left.x + 16, y, left.w - 32, 110)
            self._panel(ctrl_rect, SURFACE, LINE_SOFT, radius=9)
            self._text("Machine Controls (Player A)", ctrl_rect.x + 12, ctrl_rect.y + 10, INK, self.font_bold)
            self._text("Packet len: %s B   ·   Auto-playing A" % self.machine_len,
                       ctrl_rect.x + 12, ctrl_rect.y + 32, MUTED, self.small)
            btn_w = (ctrl_rect.w - 34) // 2
            self._button("machine_errors",
                         "Bad packets: %s" % ("ON" if self.machine_errors else "OFF"),
                         (ctrl_rect.x + 12, ctrl_rect.y + 60, btn_w, 38),
                         lambda: self._toggle("machine_errors"),
                         selected=self.machine_errors)
            self._button("machine_pretend",
                         "Pretend loss: %s" % ("ON" if self.machine_pretend else "OFF"),
                         (ctrl_rect.x + 22 + btn_w, ctrl_rect.y + 60, btn_w, 38),
                         lambda: self._toggle("machine_pretend"),
                         selected=self.machine_pretend)
            y = ctrl_rect.bottom + 10
        else:
            can_act = self.session.can_act()
            peer_duty = eng.duty and eng.turn != self.session.side
            form_h = 170 if self.feedback_text else 148
            form_rect = pygame.Rect(left.x + 16, y, left.w - 32, form_h)
            form_border = TEAL if (can_act and not peer_duty) else (AMBER if peer_duty else LINE_SOFT)
            self._panel(form_rect, SURFACE, form_border, radius=9, border_width=2 if can_act else 1)

            self._text("Send Packet", form_rect.x + 12, form_rect.y + 9, INK, self.font_bold)
            hint = "Tab · Enter to send" if can_act else "Draft allowed while waiting"
            self._text(hint, form_rect.right - 12, form_rect.y + 12, MUTED, self.tiny, right=True)

            inner_w = form_rect.w - 24
            field_gap = 8
            field_w = (inner_w - field_gap * 3) // 4
            field_y = form_rect.y + 53
            for i, name in enumerate(("seq", "ack", "rwnd", "len")):
                fx = form_rect.x + 12 + i * (field_w + field_gap)
                fkey = "pkt_" + name
                self._field(
                    fkey, name.upper(), (fx, field_y, field_w, 36),
                    self.packet_values.get(name, ""),
                    focused=self.focus == fkey,
                    dimmed=not can_act,
                    invalid=self.invalid_field == fkey,
                    label_gap=18,
                )

            btn_y = field_y + 45
            btn_gap = 10
            send_w = int((inner_w - btn_gap) * 0.56)
            err_w = inner_w - btn_gap - send_w
            send_lbl = "SEND (WINDOW 0)" if peer_duty else "SEND PACKET"
            self._button("send", send_lbl, (form_rect.x + 12, btn_y, send_w, 38),
                         self._send_packet, disabled=not can_act,
                         accent=not peer_duty, warning=peer_duty)
            self._button("error", "SEND ERROR", (form_rect.x + 12 + send_w + btn_gap, btn_y, err_w, 38),
                         self._send_error, disabled=not can_act, danger=can_act)

            if self.feedback_text:
                fb_line = self._wrap_lines(self.feedback_text, self.small_bold, inner_w, 1)[0]
                self._text(fb_line, form_rect.x + 12, btn_y + 44, self.feedback_color, self.small_bold)

            y = form_rect.bottom + 10

        # ---- Server live time-limit controls (two-player & auto modes)
        if self.role == "server":
            tl_rect = pygame.Rect(left.x + 16, y, left.w - 32, 38)
            self._panel(tl_rect, SURFACE, LINE_SOFT, radius=7)
            tl_val = self.session.time_limit
            tl_lbl = "Time limit: %ds" % tl_val if tl_val > 0 else "Time limit: OFF"
            self._text(tl_lbl, tl_rect.x + 10, tl_rect.centery, INK, self.small_bold, midleft=True)
            dis = self.session.closed
            bx = tl_rect.right - 8
            toggle_lbl = "OFF" if tl_val > 0 else "60s"
            self._button("tl_toggle", toggle_lbl, (bx - 48, tl_rect.y + 5, 48, 28),
                         lambda: self._adjust_time_limit(0 if tl_val > 0 else 60), disabled=dis)
            self._button("tl_plus", "+15s", (bx - 104, tl_rect.y + 5, 50, 28),
                         lambda: self._adjust_time_limit(tl_val + 15), disabled=dis)
            self._button("tl_minus", "-15s", (bx - 160, tl_rect.y + 5, 50, 28),
                         lambda: self._adjust_time_limit(max(0, tl_val - 15)), disabled=dis or tl_val == 0)
            y = tl_rect.bottom + 10

        # ---- Event Log (fills remaining height above footer)
        footer_h = 40
        footer_y = left.bottom - footer_h - 14
        self._text("EVENT LOG", left.x + 18, y, MUTED, self.tiny)
        if self.log_scroll > 0:
            self._text("Scrolled up (wheel down for latest)", left.right - 18, y, TEAL, self.tiny, right=True)
        log_top = y + 18
        log_h = max(72, footer_y - 12 - log_top)
        self.log_rect = pygame.Rect(left.x + 16, log_top, left.w - 32, log_h)
        self._panel(self.log_rect, SURFACE, LINE_SOFT, radius=8)
        self._draw_event_log(self.log_rect)

        # ---- Footer buttons
        saved_active = time.monotonic() < self.save_feedback_until
        save_w = left.w - 32 - 102 - 10
        self._button("save", "SAVED IN LOGS/" if saved_active else "SAVE GRAPH + LOG",
                     (left.x + 16, footer_y, save_w, footer_h), self._save, success=saved_active)
        self._button("back", "CLOSE", (left.right - 16 - 102, footer_y, 102, footer_h), self._close)

        # ---- Right column: Packet Exchange Graph View
        self._draw_timeline_panel(right)

    def _draw_event_log(self, rect):
        max_w = rect.w - 18
        wrapped = []
        for raw in self.log_lines:
            if raw.startswith(">> "):
                col = GOLD_INK
            elif raw.startswith("-- "):
                col = MUTED
            elif "ERROR" in raw or "timed out" in raw:
                col = RED
            else:
                col = INK
            for wline in self._wrap_lines(raw, self.small, max_w):
                wrapped.append((wline, col))

        line_h = self.small.get_linesize() + 2
        visible = max(1, (rect.h - 12) // line_h)
        self.log_max_scroll = max(0, len(wrapped) - visible)
        self.log_scroll = min(self.log_scroll, self.log_max_scroll)
        start = max(0, len(wrapped) - visible - self.log_scroll)

        old_clip = self.screen.get_clip()
        self.screen.set_clip(rect.inflate(-6, -6))
        for i, (line, col) in enumerate(wrapped[start:start + visible]):
            self._text(line, rect.x + 9, rect.y + 6 + i * line_h, col, self.small)
        self.screen.set_clip(old_clip)

    def _timeline_layout(self, entries, banner_w):
        rows = []
        offset = 0
        res_line_h = self.result_font.get_linesize() + 2
        for entry in entries:
            kind = entry["kind"]
            if kind == "RESULT":
                lines = self._wrap_lines(entry.get("text", ""), self.result_font, max(120, banner_w - 28), 4)
                height = max(56, len(lines) * res_line_h + 24) + 14
            elif kind == "TIMEOUT":
                height = 58
            else:
                height = 82
            rows.append((offset, height))
            offset += height
        return rows, offset

    def _draw_timeline_panel(self, right):
        eng = self.session.engine
        entries = eng.timeline_dicts()

        # Header bar
        self._text("Packet Exchange", right.x + 20, right.y + 15, INK, self.bold)
        evt_count = eng.event_count
        self._pill("%d %s" % (evt_count, "event" if evt_count == 1 else "events"),
                   right.x + 178, right.y + 17, SURFACE, MUTED)

        if not self.follow_latest and self.timeline_max_scroll > 0:
            self._button("jump_latest", "Jump to latest", (right.right - 148, right.y + 12, 128, 30),
                         self._jump_latest, accent=True)
        else:
            self._text("Real-time sequence diagram", right.right - 20, right.y + 20,
                       MUTED, self.small, right=True)

        diagram = pygame.Rect(right.x + 14, right.y + 52, right.w - 28, right.h - 66)
        self.diagram_rect = diagram
        self._panel(diagram, (250, 251, 248), LINE, radius=9)

        # Sticky column header strip
        header_h = 44
        header_rect = pygame.Rect(diagram.x + 1, diagram.y + 1, diagram.w - 2, header_h)
        pygame.draw.rect(self.screen, HEADER_BG, header_rect,
                         border_top_left_radius=8, border_top_right_radius=8)
        pygame.draw.line(self.screen, LINE, (diagram.x, diagram.y + header_h),
                         (diagram.right, diagram.y + header_h), 1)

        xa = diagram.x + 110
        xb = diagram.right - 110
        n_a = "A  ·  SERVER%s" % (" (MACHINE)" if self.session.mode == "auto" else "")
        n_b = "B  ·  CLIENT"
        a_turn = (not self.session.closed) and eng.turn == "A"
        b_turn = (not self.session.closed) and eng.turn == "B"

        ra = self._text(n_a, xa, diagram.y + header_h // 2, BLUE, self.small_bold, center=True)
        rb = self._text(n_b, xb, diagram.y + header_h // 2, GREEN, self.small_bold, center=True)
        if a_turn:
            pygame.draw.circle(self.screen, BLUE, (ra.left - 10, ra.centery), 4)
        if b_turn:
            pygame.draw.circle(self.screen, GREEN, (rb.left - 10, rb.centery), 4)

        # Clipped scrollable viewport below sticky header
        viewport = pygame.Rect(diagram.x + 2, diagram.y + header_h + 1,
                               diagram.w - 4, diagram.h - header_h - 3)
        banner_w = max(200, xb - xa - 36)
        rows, content_height = self._timeline_layout(entries, banner_w)
        pad_top = 18
        pad_bottom = 24
        total_h = pad_top + content_height + pad_bottom
        self.timeline_max_scroll = max(0, total_h - viewport.h)

        if self.follow_latest:
            self.timeline_scroll = self.timeline_max_scroll
        else:
            self.timeline_scroll = max(0, min(self.timeline_scroll, self.timeline_max_scroll))

        old_clip = self.screen.get_clip()
        self.screen.set_clip(viewport)

        # Vertical lifelines
        pygame.draw.line(self.screen, (162, 171, 168), (xa, viewport.y), (xa, viewport.bottom), 3)
        pygame.draw.line(self.screen, (162, 171, 168), (xb, viewport.y), (xb, viewport.bottom), 3)

        if not entries:
            self._text("Waiting for the first packet...", (xa + xb) // 2, viewport.y + 64,
                       MUTED, self.font, center=True)
        else:
            y0_base = viewport.y + pad_top - self.timeline_scroll
            for i, entry in enumerate(entries):
                offset, row_height = rows[i]
                row_y = y0_base + offset
                if row_y + row_height < viewport.y - 10 or row_y > viewport.bottom + 10:
                    continue
                kind = entry["kind"]
                if kind in ("PKT", "ERROR"):
                    side = entry["side"]
                    x0, x1 = (xa, xb) if side == "A" else (xb, xa)
                    cancelled = bool(entry.get("cancelled"))
                    if cancelled:
                        color = CANCEL
                    elif kind == "ERROR":
                        color = RED
                    else:
                        color = BLUE if side == "A" else GREEN
                    dashed = (kind == "ERROR") or cancelled
                    if kind == "PKT":
                        p = entry.get("pkt", {})
                        label = "#%d   seq=%s   ack=%s   rwnd=%s   len=%s" % (
                            entry["n"], p.get("seq", "-"), p.get("ack", "-"),
                            p.get("rwnd", "-"), p.get("length", "-"))
                    else:
                        label = "#%d   %s" % (entry["n"], entry.get("text") or "ERROR")
                    if entry.get("impossible"):
                        label += "   [impossible]"
                    if cancelled:
                        label += "   (cancelled)"

                    self._draw_packet_label(label, (xa + xb) // 2, row_y + 15, color,
                                            xb - xa - 28, cancelled=cancelled)
                    self._arrow((x0, row_y + 36), (x1, row_y + 64), color, dashed=dashed)
                elif kind == "TIMEOUT":
                    is_a = entry["side"] == "A"
                    x = xa if is_a else xb
                    cy = row_y + 28
                    pygame.draw.circle(self.screen, PANEL, (x, cy), 8)
                    pygame.draw.circle(self.screen, RED, (x, cy), 8, 2)
                    msg = "#%d  Player %s timed out (-1)" % (entry["n"], entry["side"])
                    if is_a:
                        self._text(msg, x + 16, cy, RED, self.small_bold, midleft=True)
                    else:
                        self._text(msg, x - 16, cy, RED, self.small_bold, midright=True)
                else:
                    # RESULT banner
                    banner_h = row_height - 14
                    banner = pygame.Rect(xa + 18, row_y + 5, banner_w, banner_h)
                    pygame.draw.rect(self.screen, GOLD_BG, banner, border_radius=7)
                    pygame.draw.rect(self.screen, GOLD, banner, 1, border_radius=7)
                    accent_bar = pygame.Rect(banner.x, banner.y, 5, banner.h)
                    pygame.draw.rect(self.screen, GOLD, accent_bar,
                                     border_top_left_radius=7, border_bottom_left_radius=7)
                    lines = self._wrap_lines(entry.get("text", ""), self.result_font, banner.w - 28, 4)
                    lh = self.result_font.get_linesize() + 2
                    start_y = banner.centery - (len(lines) * lh) // 2 + lh // 2
                    for li, line in enumerate(lines):
                        self._text(line, banner.centerx + 2, start_y + li * lh,
                                   GOLD_INK, self.result_font, center=True)

        # Subtle scrollbar thumb when scrollable
        if self.timeline_max_scroll > 0:
            track_h = viewport.h - 16
            thumb_h = max(32, int(track_h * (viewport.h / total_h)))
            ratio = self.timeline_scroll / self.timeline_max_scroll
            thumb_y = viewport.y + 8 + int((track_h - thumb_h) * ratio)
            thumb = pygame.Rect(viewport.right - 9, thumb_y, 5, thumb_h)
            pygame.draw.rect(self.screen, (190, 198, 194), thumb, border_radius=3)

        self.screen.set_clip(old_clip)

    def _draw_packet_label(self, text, center_x, center_y, color, max_width, cancelled=False):
        lines = self._wrap_lines(text, self.packet_font, max(120, max_width - 16), 2)
        line_h = self.packet_font.get_linesize()
        text_width = max(self.packet_font.size(line)[0] for line in lines)
        plate = pygame.Rect(0, 0, text_width + 18, len(lines) * line_h + 8)
        plate.center = (center_x, center_y)
        fill = (244, 245, 242) if cancelled else PANEL
        border = LINE_SOFT if cancelled else LINE
        pygame.draw.rect(self.screen, fill, plate, border_radius=5)
        pygame.draw.rect(self.screen, border, plate, 1, border_radius=5)
        first_y = plate.centery - (len(lines) * line_h) // 2 + line_h // 2
        for line_i, line in enumerate(lines):
            self._text(line, plate.centerx, first_y + line_i * line_h, color, self.packet_font, center=True)

    def _arrow(self, start, end, color, dashed=False):
        if dashed:
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = max(1.0, (dx * dx + dy * dy) ** 0.5)
            ux, uy = dx / length, dy / length
            pos = 0.0
            while pos < length - 12:
                stop = min(pos + 9, length - 12)
                pygame.draw.line(self.screen, color,
                                 (start[0] + ux * pos, start[1] + uy * pos),
                                 (start[0] + ux * stop, start[1] + uy * stop), 2)
                pos += 15
        else:
            pygame.draw.line(self.screen, color, start, end, 2)
        angle = math.atan2(end[1] - start[1], end[0] - start[0])
        points = [
            end,
            (end[0] - 12 * math.cos(angle - 0.42), end[1] - 12 * math.sin(angle - 0.42)),
            (end[0] - 12 * math.cos(angle + 0.42), end[1] - 12 * math.sin(angle + 0.42)),
        ]
        pygame.draw.polygon(self.screen, color, points)

    # --------------------------------------------------------------- updates
    def _update(self):
        if self.state != "game":
            return
        if self.role == "server" and self.accept_q is not None:
            try:
                conn, addr = self.accept_q.get_nowait()
                if conn is None:
                    self.status = "Accept failed: %s" % addr
                    self._toast("Accept failed", RED)
                else:
                    if self.listener:
                        self.listener.close()
                    self.listener = None
                    self._info("Client connected from %s:%s" % addr)
                    self._start_session(conn)
                    self.accept_q = None
            except queue.Empty:
                pass
        if self.connect_q is not None:
            try:
                conn, error = self.connect_q.get_nowait()
                self.connect_q = None
                if conn is None:
                    self.status = "Connect failed: %s" % error
                    self._toast("Connect failed", RED)
                else:
                    self._start_session(conn)
            except queue.Empty:
                pass
        if self.session:
            self.session.poll()
            if self.session.engine and self.session.closed:
                self.status = "Connection closed"

    # --------------------------------------------------------------- actions
    def _set_role(self, role):
        self.role = role
        self.focus = None

    def _set_mode(self, mode):
        self.mode = mode

    def _toggle_first(self):
        self.first = "B" if self.first == "A" else "A"

    def _toggle(self, name):
        setattr(self, name, not getattr(self, name))
        if self.session and self.role == "server" and self.session.mode == "auto":
            self.session.set_bot_switches(self.machine_errors, self.machine_pretend)
            self._info("Machine settings updated.")
            self._toast("Machine settings updated", TEAL)

    def _adjust_time_limit(self, seconds):
        if not self.session or self.role != "server" or self.session.closed:
            return
        seconds = max(0, min(9999, int(seconds)))
        self.limit_text = str(seconds)
        self.session.set_time_limit(seconds)
        msg = "Time limit set to %ds." % seconds if seconds > 0 else "Time limit turned OFF."
        self._info(msg)
        self._toast(msg, TEAL)

    def _jump_latest(self):
        self.follow_latest = True
        self.timeline_scroll = self.timeline_max_scroll

    def _copy_local_ip(self):
        if _clipboard_set(self.local_ip):
            self._toast("Copied IP: %s" % self.local_ip, TEAL)
        else:
            self._toast("Clipboard unavailable", AMBER)

    def _fill_my_ip(self):
        parts = self.local_ip.split(".")
        if len(parts) == 4:
            self.host_octets = list(parts)
            self._toast("Filled client IP: %s" % self.local_ip, TEAL)

    def _fill_localhost(self):
        self.host_octets = ["127", "0", "0", "1"]
        self._toast("Filled 127.0.0.1", TEAL)

    def _paste_ip(self):
        raw = _clipboard_get().strip()
        if not raw:
            self._toast("Clipboard is empty", AMBER)
            return
        host_part = raw
        port_part = None
        if ":" in raw:
            host_part, port_part = raw.split(":", 1)
            host_part = host_part.strip()
            port_part = port_part.strip()
        parts = [p.strip() for p in host_part.split(".")]
        try:
            if len(parts) != 4 or any(not 0 <= int(p) <= 255 for p in parts):
                raise ValueError
            self.host_octets = [str(int(p)) for p in parts]
            if port_part is not None and port_part.isdigit() and 1 <= int(port_part) <= 65535:
                self.port_text = str(int(port_part))
            self._toast("Pasted IP: %s" % ".".join(self.host_octets), TEAL)
        except ValueError:
            self._toast("Clipboard does not contain a valid IPv4 address", RED)

    def _start_from_form(self):
        try:
            port = int(self.port_text)
            limit = int(self.limit_text)
            max_rwnd = int(self.max_rwnd_text)
            host = ".".join(str(int(v)) for v in self.host_octets)
            mlen = int(self.machine_len)
            if not 1 <= port <= 65535 or limit < 0 or max_rwnd < 1 or mlen < 1:
                raise ValueError
            if any(not 0 <= int(v) <= 255 for v in self.host_octets):
                raise ValueError
        except ValueError:
            self.status = "Enter valid IP (0-255), port (1-65535), time limit (>=0), max rwnd and machine len (>=1)."
            self._toast("Invalid connection or game settings", RED)
            return
        opts = dict(role=self.role, host=host, port=port, mode=self.mode, first=self.first,
                    time_limit=limit, max_rwnd=max_rwnd, late_acks=self.late_acks,
                    machine_errors=self.machine_errors,
                    machine_pretend=self.machine_pretend, machine_len=mlen,
                    open_client=True)
        self._start(opts)

    def _open_local_client(self, port):
        """Auto mode: open the human player's window (player B) on this computer.

        It is still a separate client program that connects to this server over a
        TCP socket, so the client-server architecture stays the same."""
        main_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
        try:
            self.local_client = subprocess.Popen(
                [sys.executable, main_py, "client", "--host", "127.0.0.1", "--port", str(port)])
            self.status = "Machine (A) is ready on port %d; opening your player window (B)..." % port
        except OSError as exc:
            self.status = ("Could not open the player window (%s). Start it yourself: "
                           "python main.py client --host 127.0.0.1 --port %d" % (exc, port))

    def _start(self, opts):
        self.opts = opts
        self.role = opts["role"]
        self.port_text = str(opts.get("port", net.DEFAULT_PORT))
        max_rwnd = max(1, int(opts.get("max_rwnd", MAX_RWND)))
        self.max_rwnd_text = str(max_rwnd)
        self.status = "Starting server..." if self.role == "server" else "Connecting to %s:%s..." % (
            opts["host"], opts["port"])
        self.state = "game"
        self.session = None
        self.accept_q = None
        self.connect_q = None
        self.focus = None
        self.invalid_field = None
        self.feedback_text = ""
        self.save_feedback_until = 0.0
        self.log_lines = []
        self.log_scroll = 0
        self.timeline_scroll = 0
        self.follow_latest = True
        self.packet_values = {"seq": "0", "ack": "0", "rwnd": str(max_rwnd), "len": "0"}
        if self.role == "server":
            try:
                self.listener = net.listen(opts["port"])
            except OSError as exc:
                self.status = "Cannot listen: %s" % exc
                self.state = "launcher"
                self._toast("Cannot bind port %s" % opts["port"], RED)
                return
            self.accept_q = queue.Queue()
            net.accept_async(self.listener, self.accept_q)
            self.status = "Listening on port %d; waiting for client..." % opts["port"]
            if opts.get("mode") == "auto" and opts.get("open_client"):
                self._open_local_client(opts["port"])
        else:
            result_q = queue.Queue()
            self.connect_q = result_q

            def connect_worker():
                try:
                    result_q.put((net.connect(opts["host"], opts["port"]), None))
                except OSError as exc:
                    result_q.put((None, str(exc)))

            threading.Thread(target=connect_worker, daemon=True).start()

    def _start_session(self, conn):
        o = self.opts
        cfg = BotConfig(send_impossible=o.get("machine_errors", False),
                        pretend_loss=o.get("machine_pretend", False),
                        data_len=int(o.get("machine_len", 10)))
        max_rwnd = max(1, int(o.get("max_rwnd", MAX_RWND)))
        self.session = Session(self.role, conn, mode=o.get("mode", "two"), first=o.get("first", "A"),
                               time_limit=o.get("time_limit", 60), max_rwnd=max_rwnd,
                               late_acks=o.get("late_acks", True),
                               bot_cfg=cfg, debug=self.debug)
        self.session.on_event = self._on_event
        self.session.on_info = self._info
        self.session.on_start = self._on_session_start
        self.status = "Game started" if self.role == "server" else "Connected"
        if self.role == "server":
            self._info("Game started. Mode: %s. First sender: %s. Max rwnd: %d. Time limit: %ss." %
                       ("auto" if o["mode"] == "auto" else "two-player", o["first"], max_rwnd, o["time_limit"]))
            self._on_session_start()

    def _on_session_start(self):
        if self.session:
            self.packet_values = {"seq": "0", "ack": "0", "rwnd": str(self.session.max_rwnd), "len": "0"}
            if self.session.can_act():
                self.focus = "pkt_seq"
                self.replace_on_input = True

    def _on_event(self, entries, msgs):
        for entry in entries:
            if entry.kind != "RESULT":
                self.log_lines.append(describe(entry))
        self.log_lines.extend(">> " + msg for msg in msgs)
        self.log_scroll = 0
        self.follow_latest = True
        self.save_feedback_until = 0.0
        self.invalid_field = None
        if msgs:
            self._set_feedback(msgs[-1], GOLD_INK)
        else:
            self.feedback_text = ""

    def _info(self, text):
        self.log_lines.append("-- " + text)
        self.status = text
        if "not your turn" in text.lower() or "rejected" in text.lower() or "acted first" in text.lower():
            self._set_feedback(text, RED)
            self._toast(text, RED)

    def _set_feedback(self, text, color=MUTED):
        self.feedback_text = text
        self.feedback_color = color

    def _send_packet(self):
        if not self.session or not self.session.engine:
            return
        if not self.session.can_act():
            msg = "It is not your turn." if not self.session.closed else "Connection is closed."
            self._set_feedback(msg, RED)
            self._toast(msg, AMBER)
            return
        vals = {}
        for key in ("seq", "ack", "rwnd", "len"):
            raw = self.packet_values.get(key, "").strip()
            try:
                vals[key] = int(raw)
            except ValueError:
                msg = "Enter a whole number for %s." % key.upper()
                self.invalid_field = "pkt_" + key
                self.focus = "pkt_" + key
                self.replace_on_input = True
                self._set_feedback(msg, RED)
                self._toast(msg, RED)
                return
        self.invalid_field = None
        error = self.session.act({"kind": "PKT", **vals})
        if error:
            self._set_feedback(error, RED)
            self._toast(error, RED)
        else:
            self.feedback_text = ""

    def _send_error(self):
        if not self.session or not self.session.engine:
            return
        if not self.session.can_act():
            msg = "It is not your turn." if not self.session.closed else "Connection is closed."
            self._set_feedback(msg, RED)
            self._toast(msg, AMBER)
            return
        self.invalid_field = None
        error = self.session.act({"kind": "ERROR"})
        if error:
            self._set_feedback(error, RED)
            self._toast(error, RED)
        else:
            self.feedback_text = ""

    def _save(self):
        if not self.session or not self.session.engine:
            self._toast("Timeline is available after the game starts.", AMBER)
            return
        os.makedirs("logs", exist_ok=True)
        base = os.path.join("logs", "timeline_%s_%s" % (self.role, time.strftime("%Y%m%d-%H%M%S")))
        try:
            self.session.export_json(base + ".json")
            with open(base + ".txt", "w", encoding="utf-8") as out:
                out.write("\n".join(self.log_lines) + "\n")
            names = ("A (server%s)" % (", machine" if self.session.mode == "auto" else ""), "B (client)")
            export_png(self.session.engine.timeline_dicts(), base + ".png", names)
            self.save_feedback_until = time.monotonic() + 3.0
            self._set_feedback("Saved PNG, JSON and log in logs/", GREEN)
            self._toast("Graph and log saved in logs/", GREEN)
        except ImportError:
            self._set_feedback("JSON and text log saved (PNG needs Matplotlib).", GOLD_INK)
            self._toast("Log saved; PNG export needs Matplotlib", AMBER)

    def _close(self, silent=False):
        if self.session:
            try:
                self.session.close()
            except OSError:
                pass
        if self.listener:
            try:
                self.listener.close()
            except OSError:
                pass
        self.session = None
        self.listener = None
        self.accept_q = None
        self.connect_q = None
        self.focus = None
        self.invalid_field = None
        self.feedback_text = ""
        self.state = "launcher"
        self.status = "Game closed. Choose a role to start again."
        if not silent:
            self._toast("Returned to launcher", SLATE)

    # ----------------------------------------------------------------- input
    def _mouse_down(self, pos):
        for key, (rect, action) in list(self.buttons.items()):
            if rect.collidepoint(pos):
                action()
                return
        for key, (rect, _) in list(self.fields.items()):
            if rect.collidepoint(pos):
                self.focus = key
                self.replace_on_input = True
                return
        self.focus = None
        self.replace_on_input = False

    def _key_down(self, event):
        if event.key == pygame.K_v and (event.mod & pygame.KMOD_CTRL):
            if self.state == "launcher" and self.role == "client":
                self._paste_ip()
            return
        if event.key == pygame.K_c and (event.mod & pygame.KMOD_CTRL):
            if self.state == "launcher" and self.focus is None:
                self._copy_local_ip()
            return
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if self.state == "launcher":
                self._start_from_form()
            elif self.state == "game":
                self._send_packet()
            return
        if event.key == pygame.K_TAB:
            direction = -1 if event.mod & pygame.KMOD_SHIFT else 1
            if self.state == "game":
                order = ["pkt_seq", "pkt_ack", "pkt_rwnd", "pkt_len"]
                if not any(k in self.fields for k in order):
                    return
                idx = order.index(self.focus) if self.focus in order else (-1 if direction > 0 else 0)
                self.focus = order[(idx + direction) % len(order)]
                self.replace_on_input = True
            elif self.state == "launcher":
                order = (["ip0", "ip1", "ip2", "ip3", "port"]
                         if self.role == "client" else
                         ["port", "limit", "max_rwnd"] + (["machine_len"] if self.mode == "auto" else []))
                idx = order.index(self.focus) if self.focus in order else (-1 if direction > 0 else 0)
                self.focus = order[(idx + direction) % len(order)]
                self.replace_on_input = True
            return
        if not self.focus:
            return
        if event.key == pygame.K_BACKSPACE:
            self._edit_field(self.focus, "backspace")
        elif event.key == pygame.K_DELETE:
            self._edit_field(self.focus, "clear")
        elif event.unicode.isdigit():
            self._edit_field(self.focus, event.unicode)
        elif event.unicode == "-" and self.focus.startswith("pkt_"):
            self._edit_field(self.focus, "-")

    def _edit_field(self, key, char):
        def edit(value, maximum):
            if char == "clear":
                self.replace_on_input = False
                return ""
            if char == "backspace":
                self.replace_on_input = False
                return value[:-1]
            if self.replace_on_input:
                value = ""
                self.replace_on_input = False
            if char == "-":
                return "-" if not value else value
            return (value + char)[-maximum:]

        if key == self.invalid_field:
            self.invalid_field = None
            self.feedback_text = ""

        if key.startswith("ip"):
            i = int(key[-1])
            self.host_octets[i] = edit(self.host_octets[i], 3)
        elif key == "port":
            self.port_text = edit(self.port_text, 5)
        elif key == "limit":
            self.limit_text = edit(self.limit_text, 4)
        elif key == "max_rwnd":
            self.max_rwnd_text = edit(self.max_rwnd_text, 6)
        elif key == "machine_len":
            self.machine_len = edit(self.machine_len, 3)
        elif key.startswith("pkt_"):
            name = key[4:]
            val = self.packet_values.get(name, "")
            self.packet_values[name] = edit(val, 9)

    def _wheel(self, amount, pos=None):
        if self.state != "game":
            return
        if pos is not None and self.log_rect.collidepoint(pos):
            # Natural scroll: wheel up (amount < 0) increases log_scroll (older lines),
            # wheel down (amount > 0) decreases log_scroll (back to latest).
            self.log_scroll = max(0, min(self.log_max_scroll, self.log_scroll - amount))
            return
        # Default / diagram hover: scroll packet timeline
        new_scroll = max(0, min(self.timeline_max_scroll, self.timeline_scroll + amount * 32))
        self.timeline_scroll = new_scroll
        if amount < 0:
            self.follow_latest = False
        elif new_scroll >= self.timeline_max_scroll:
            self.follow_latest = True

    # ------------------------------------------------------------------ draw
    def _draw(self):
        self.fields = {}
        self.buttons = {}
        if self.state == "launcher":
            self._draw_launcher()
        else:
            self._draw_game()
        if time.monotonic() < self.toast_until:
            self._draw_toast()

    def _draw_toast(self):
        w, _ = self.screen.get_size()
        toast = self.small_bold.render(self.toast_text, True, PANEL)
        rect = pygame.Rect(0, 0, min(w - 32, toast.get_width() + 36), 36)
        rect.midtop = (w // 2, 12)
        pygame.draw.rect(self.screen, self.toast_color, rect, border_radius=8)
        self.screen.blit(toast, toast.get_rect(center=rect.center))

    def _toast(self, text, color=GREEN):
        self.toast_text = text
        self.toast_color = color
        self.toast_until = time.monotonic() + 2.2


def run(opts=None, debug=False):
    PygameApp(opts, debug).run()
