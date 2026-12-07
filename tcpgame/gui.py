"""Pygame interface for the TCP exchange game."""

import math
import os
import queue
import socket
import threading
import time

import pygame

from . import net
from .bot import BotConfig
from .session import Session, describe
from .timeline import export_png

WIDTH, HEIGHT = 1440, 900
BG = (242, 240, 232)
PANEL = (255, 255, 252)
INK = (35, 46, 49)
MUTED = (105, 117, 118)
TEAL = (0, 112, 108)
BLUE = (31, 111, 209)
GREEN = (22, 136, 74)
RED = (190, 56, 49)
LINE = (211, 216, 210)
GOLD = (184, 134, 11)


def _timeline_layout(entries):
    rows = []
    offset = 0
    for entry in entries:
        height = 112 if entry["kind"] == "RESULT" else 82
        rows.append((offset, height))
        offset += height
    return rows, offset


def _local_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


class PygameApp:
    def __init__(self, opts=None, debug=False):
        pygame.init()
        pygame.display.set_caption("TCP Game | Packet Exchange")
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.RESIZABLE)
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont("trebuchetms", 17)
        self.small = pygame.font.SysFont("trebuchetms", 14)
        self.packet_font = pygame.font.SysFont("trebuchetms", 16, bold=True)
        self.result_font = pygame.font.SysFont("trebuchetms", 13, bold=True)
        self.bold = pygame.font.SysFont("trebuchetms", 20, bold=True)
        self.title_font = pygame.font.SysFont("georgia", 34, bold=True)
        self.debug = debug
        self.state = "launcher"
        self.role = "server"
        self.host_octets = ["127", "0", "0", "1"]
        self.port_text = str(net.DEFAULT_PORT)
        self.mode = "two"
        self.first = "A"
        self.limit_text = "60"
        self.machine_len = "10"
        self.machine_errors = False
        self.machine_pretend = False
        self.fields = {}
        self.focus = None
        self.replace_on_input = False
        self.buttons = {}
        self.status = "Choose a role, then start the game."
        self.save_feedback = False
        self.toast_text = ""
        self.toast_color = GREEN
        self.toast_until = 0.0
        self.session = None
        self.listener = None
        self.accept_q = None
        self.connect_q = None
        self.timeline_scroll = 0
        self.follow_latest = True
        self.log_lines = []
        self.log_scroll = 0
        self.last_packet = "No packet received yet."
        self.last_tick = time.monotonic()
        if opts is not None:
            self.role = opts["role"]
            self.port_text = str(opts.get("port", net.DEFAULT_PORT))
            self.mode = opts.get("mode", "two")
            self.first = opts.get("first", "A")
            self.limit_text = str(opts.get("time_limit", 60))
            self.machine_len = str(opts.get("machine_len", 10))
            self.machine_errors = opts.get("machine_errors", False)
            self.machine_pretend = opts.get("machine_pretend", False)
            self._start(opts)

    def run(self):
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.VIDEORESIZE:
                    self.screen = pygame.display.set_mode(event.size, pygame.RESIZABLE)
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    if event.button == 1:
                        self._mouse_down(event.pos)
                    elif event.button == 4:
                        self._wheel(-3)
                    elif event.button == 5:
                        self._wheel(3)
                elif event.type == pygame.MOUSEWHEEL:
                    self._wheel(-event.y * 3)
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        if self.state == "game":
                            running = False
                        else:
                            running = False
                    else:
                        self._key_down(event)
            self._update()
            self._draw()
            pygame.display.flip()
            self.clock.tick(60)
        self._close()
        pygame.quit()

    def _text(self, text, x, y, color=INK, font=None, center=False):
        surf = (font or self.font).render(str(text), True, color)
        rect = surf.get_rect()
        if center:
            rect.center = (x, y)
        else:
            rect.topleft = (x, y)
        self.screen.blit(surf, rect)
        return rect

    def _panel(self, rect, color=PANEL, border=LINE, radius=8):
        pygame.draw.rect(self.screen, color, rect, border_radius=radius)
        if border:
            pygame.draw.rect(self.screen, border, rect, 1, border_radius=radius)

    def _button(self, key, label, rect, action, selected=False, disabled=False, accent=False, success=False):
        rect = pygame.Rect(rect)
        fill = GREEN if success else (TEAL if accent else (INK if selected else PANEL))
        fg = PANEL if selected or accent or success else INK
        if disabled:
            fill, fg = (229, 231, 225), MUTED
        pygame.draw.rect(self.screen, fill, rect, border_radius=6)
        pygame.draw.rect(self.screen, LINE if not selected and not accent else fill, rect, 1, border_radius=6)
        self._text(label, rect.centerx, rect.centery, fg, self.small, center=True)
        if not disabled:
            self.buttons[key] = (rect, action)

    def _field(self, key, label, rect, value, focused=False, width_label=None):
        rect = pygame.Rect(rect)
        if label:
            self._text(label, rect.x, rect.y - 24, MUTED, self.small)
        pygame.draw.rect(self.screen, PANEL, rect, border_radius=5)
        pygame.draw.rect(self.screen, TEAL if focused else LINE, rect, 2 if focused else 1, border_radius=5)
        self._text(value, rect.centerx, rect.centery, INK, self.font, center=True)
        self.fields[key] = (rect, value)

    def _draw_launcher(self):
        w, h = self.screen.get_size()
        self.screen.fill(BG)
        self._text("TCP Game", 68, 46, INK, self.title_font)
        self._text("A live view of every packet in the exchange", 72, 94, MUTED, self.font)
        panel = pygame.Rect(68, 150, min(780, w - 136), min(660, h - 190))
        self._panel(panel)
        x, y = panel.x + 28, panel.y + 26
        self._text("Choose your role", x, y, INK, self.bold)
        self._button("role_server", "SERVER  /  Player A", (x, y + 42, 220, 42),
                     lambda: self._set_role("server"), self.role == "server")
        self._button("role_client", "CLIENT  /  Player B", (x + 232, y + 42, 220, 42),
                     lambda: self._set_role("client"), self.role == "client")
        y += 116
        if self.role == "server":
            self._text("Your server address", x, y, INK, self.bold)
            self._text("LAN address", x, y + 34, MUTED, self.small)
            self._text("%s : %s" % (_local_ip(), self.port_text), x + 110, y + 30, TEAL, self.bold)
            self._text("Give this address to the client on your network. For this computer, use 127.0.0.1.",
                       x, y + 62, MUTED, self.small)
        else:
            self._text("Server IP address", x, y, INK, self.bold)
            labels = ("1st", "2nd", "3rd", "4th")
            for i, octet in enumerate(self.host_octets):
                bx = x + i * 92
                self._field("ip%d" % i, labels[i], (bx, y + 42, 72, 42), octet,
                            self.focus == "ip%d" % i)
                if i < 3:
                    self._text(".", bx + 79, y + 50, MUTED, self.bold, center=True)
            self._text("Enter each number from 0 to 255.", x, y + 94, MUTED, self.small)
        self._text("Port", x, y + 130, MUTED, self.small)
        self._field("port", "", (x + 70, y + 123, 112, 40), self.port_text, self.focus == "port")
        self._text("Game setup", x, y + 184, INK, self.bold)
        server = self.role == "server"
        self._button("mode_two", "TWO PLAYERS", (x, y + 222, 164, 38), lambda: self._set_mode("two"),
                     self.mode == "two", not server)
        self._button("mode_auto", "VS MACHINE", (x + 174, y + 222, 164, 38),
                     lambda: self._set_mode("auto"), self.mode == "auto", not server)
        self._text("First sender", x, y + 280, MUTED, self.small)
        self._button("first", "Player %s  (change)" % self.first, (x + 115, y + 273, 186, 36),
                     self._toggle_first, disabled=not server)
        self._text("Time limit (seconds, 0 = off)", x, y + 335, MUTED, self.small)
        self._field("limit", "", (x + 230, y + 327, 90, 38), self.limit_text, self.focus == "limit")
        if self.mode == "auto":
            self._button("machine_errors", "Impossible packets: %s" % ("ON" if self.machine_errors else "OFF"),
                         (x, y + 382, 220, 36), lambda: self._toggle("machine_errors"),
                         selected=self.machine_errors, disabled=not server)
            self._button("machine_pretend", "Pretend loss: %s" % ("ON" if self.machine_pretend else "OFF"),
                         (x + 230, y + 382, 180, 36), lambda: self._toggle("machine_pretend"),
                         selected=self.machine_pretend, disabled=not server)
        self._button("start", "START GAME", (x, panel.bottom - 72, 210, 46), self._start_from_form, accent=True)
        self._text(self.status, x + 230, panel.bottom - 65, MUTED, self.small)
        self._text("The exchange diagram updates as soon as the server confirms each event.",
                   72, min(panel.bottom + 22, h - 28), MUTED, self.small)

    def _draw_game(self):
        w, h = self.screen.get_size()
        self.screen.fill(BG)
        left_w = min(420, max(350, int(w * .31)))
        margin = 24
        left = pygame.Rect(margin, margin, left_w, h - 2 * margin)
        right = pygame.Rect(left.right + 18, margin, w - left.right - 42, h - 2 * margin)
        self._panel(left)
        self._panel(right)
        self._text("TCP Game", left.x + 20, left.y + 16, INK, self.bold)
        role_text = "SERVER / Player A" if self.role == "server" else "CLIENT / Player B"
        self._text(role_text, left.x + 20, left.y + 48, TEAL, self.small)
        if not self.session or not self.session.engine:
            self._text("Waiting for the other player", left.x + 20, left.y + 150, INK, self.bold)
            self._text(self.status[:52], left.x + 20, left.y + 184, MUTED, self.small)
            self._button("back", "CLOSE", (left.x + 20, left.bottom - 62, 92, 40), self._close)
            self._text("Packet events will appear here after the game connects.",
                       right.x + 28, right.y + 110, MUTED, self.font)
            return
        score = "A %d   :   %d B" % (self.session.engine.score["A"], self.session.engine.score["B"])
        self._text(score, left.x + 20, left.y + 108, INK, self.title_font)
        turn = self._turn_text()
        left_time = self.session.time_left()
        timer_rect = pygame.Rect(left.x + 20, left.y + 158, left.w - 40, 54)
        timer_color = (116, 128, 124) if left_time is None else RED if left_time <= 10 else TEAL
        pygame.draw.rect(self.screen, timer_color, timer_rect, border_radius=6)
        self._text("TIME LEFT", timer_rect.x + 12, timer_rect.y + 7, (232, 241, 238), self.small)
        timer = "OFF" if left_time is None else "%d s" % int(left_time + .999)
        self._text(timer, timer_rect.x + 12, timer_rect.y + 25, PANEL, self.bold)
        self._text(turn[:52], left.x + 20, left.y + 220, TEAL, self.small)

        engine = self.session.engine
        state = engine.bad.snapshot if engine.bad else engine.state
        self._text("LAST GOOD STATE", left.x + 20, left.y + 245, MUTED, self.small)
        for i, side in enumerate(("A", "B")):
            side_state = state.sides[side]
            summary = "%s sent %d | ACK %d | received %d" % (
                side, side_state.snd_max, side_state.snd_una, side_state.rcv_nxt)
            self._text(summary, left.x + 20, left.y + 265 + i * 18, INK, self.small)

        form_y = left.y + 302
        self._text("Send packet", left.x + 20, form_y, INK, self.bold)
        field_w = (left.w - 58) // 4
        names = ("seq", "ack", "rwnd", "len")
        for i, name in enumerate(names):
            fx = left.x + 20 + i * (field_w + 6)
            self._field("pkt_" + name, name, (fx, form_y + 38, field_w, 42),
                        self.packet_values.get(name, ""), self.focus == "pkt_" + name)
        can_act = self.session.can_act()
        self._button("send", "SEND PACKET", (left.x + 20, form_y + 100, 170, 42),
                     self._send_packet, disabled=not can_act, accent=True)
        self._button("error", "SEND ERROR", (left.x + 204, form_y + 100, 150, 42),
                     self._send_error, disabled=not can_act)
        self._text(self.last_packet[:50], left.x + 20, form_y + 157, MUTED, self.small)

        if self.role == "server":
            self._text("Server controls", left.x + 20, form_y + 194, INK, self.bold)
            self._text("Time limit", left.x + 20, form_y + 230, MUTED, self.small)
            self._field("limit", "", (left.x + 112, form_y + 221, 78, 36), self.limit_text,
                        self.focus == "limit")
            self._button("apply_limit", "APPLY", (left.x + 200, form_y + 221, 84, 36), self._apply_limit)
            if self.session.mode == "auto":
                self._button("machine_errors", "Bad packets %s" % ("ON" if self.machine_errors else "OFF"),
                             (left.x + 20, form_y + 270, 160, 34), lambda: self._toggle("machine_errors"),
                             selected=self.machine_errors)
                self._button("machine_pretend", "Loss %s" % ("ON" if self.machine_pretend else "OFF"),
                             (left.x + 190, form_y + 270, 125, 34), lambda: self._toggle("machine_pretend"),
                             selected=self.machine_pretend)

        log_y = form_y + (320 if self.role == "server" and self.session.mode == "auto" else
                          270 if self.role == "server" else 205)
        log_top = left.y + log_y
        self._text("EVENT LOG", left.x + 20, log_top, INK, self.small)
        log_rect = pygame.Rect(left.x + 20, log_top + 22, left.w - 40,
                               max(42, left.bottom - 72 - (log_top + 22)))
        self._panel(log_rect, (248, 249, 246))
        old_clip = self.screen.get_clip()
        self.screen.set_clip(log_rect.inflate(-8, -8))
        line_h = 18
        shown = max(1, (log_rect.h - 10) // line_h)
        start = max(0, len(self.log_lines) - shown - self.log_scroll)
        for i, line in enumerate(self.log_lines[start:start + shown]):
            col = GOLD if line.startswith(">> ") else MUTED if line.startswith("-- ") else INK
            self._text(line[:49], log_rect.x + 8, log_rect.y + 6 + i * line_h, col, self.small)
        self.screen.set_clip(old_clip)
        self._button("save", "GRAPH SAVED" if self.save_feedback else "SAVE GRAPH + LOG",
                 (left.x + 20, left.bottom - 62, 190, 40), self._save, success=self.save_feedback)
        self._button("back", "CLOSE", (left.right - 112, left.bottom - 62, 92, 40), self._close)

        title_y = right.y + 18
        self._text("PACKET EXCHANGE", right.x + 22, title_y, INK, self.bold)
        self._text("Every confirmed event appears here in real time", right.x + 22, title_y + 28, MUTED, self.small)
        diagram = pygame.Rect(right.x + 12, right.y + 65, right.w - 24, right.h - 82)
        self._panel(diagram, (250, 251, 248))
        entries = self.session.engine.timeline_dicts()
        rows, content_height = _timeline_layout(entries)
        available_h = diagram.h - 76
        max_scroll = max(0, content_height - available_h)
        self.timeline_scroll = min(self.timeline_scroll, max_scroll)
        if content_height > available_h and self.follow_latest:
            self.timeline_scroll = max_scroll
        old_clip = self.screen.get_clip()
        self.screen.set_clip(diagram.inflate(-2, -2))
        xa, xb = diagram.x + 80, diagram.right - 80
        ytop = diagram.y + 62 - self.timeline_scroll
        pygame.draw.line(self.screen, (154, 164, 161), (xa, diagram.y + 52),
                         (xa, diagram.bottom - 10), 3)
        pygame.draw.line(self.screen, (154, 164, 161), (xb, diagram.y + 52),
                         (xb, diagram.bottom - 10), 3)
        n_a = "A  SERVER%s" % (" / MACHINE" if self.session.mode == "auto" else "")
        n_b = "B  CLIENT"
        self._text(n_a, xa, diagram.y + 28, BLUE, self.small, center=True)
        self._text(n_b, xb, diagram.y + 28, GREEN, self.small, center=True)
        for i, entry in enumerate(entries):
            offset, row_height = rows[i]
            y = ytop + offset
            if y < diagram.y + 43 or y > diagram.bottom:
                continue
            kind = entry["kind"]
            if kind in ("PKT", "ERROR"):
                side = entry["side"]
                x0, x1 = (xa, xb) if side == "A" else (xb, xa)
                color = RED if kind == "ERROR" else (156, 161, 158) if entry.get("cancelled") else (BLUE if side == "A" else GREEN)
                self._arrow((x0, y), (x1, y + 34), color, dashed=kind == "ERROR" or entry.get("cancelled", False))
                label = "#%d  seq=%s  ack=%s  rwnd=%s  len=%s" % (
                    entry["n"], entry.get("pkt", {}).get("seq", "-"), entry.get("pkt", {}).get("ack", "-"),
                    entry.get("pkt", {}).get("rwnd", "-"), entry.get("pkt", {}).get("length", "-")) if kind == "PKT" else "#%d  %s" % (entry["n"], entry.get("text") or "ERROR")
                if entry.get("impossible"):
                    label += "  [impossible]"
                if entry.get("cancelled"):
                    label += "  (cancelled)"
                self._draw_packet_label(label, (xa + xb) // 2, y - 25, color, xb - xa - 24)
            elif kind == "TIMEOUT":
                x = xa if entry["side"] == "A" else xb
                pygame.draw.circle(self.screen, RED, (x, y + 22), 8, 2)
                self._text("#%d timeout -1" % entry["n"], x + (22 if x == xa else -22), y + 12,
                           RED, self.small, center=x != xa)
            else:
                banner_height = min(row_height - 4, self.result_font.get_linesize() * 3 + 10)
                banner = pygame.Rect(xa + 18, y + 2, xb - xa - 36, banner_height)
                pygame.draw.rect(self.screen, (255, 247, 215), banner, border_radius=4)
                pygame.draw.rect(self.screen, GOLD, banner, 1, border_radius=4)
                lines = self._wrap_lines(entry.get("text", ""), self.result_font, banner.w - 14, 3)
                line_h = self.result_font.get_linesize()
                first_y = banner.centery - (len(lines) * line_h) // 2 + line_h // 2
                for line_i, line in enumerate(lines):
                    self._text(line, banner.centerx, first_y + line_i * line_h,
                               (107, 79, 0), self.result_font, center=True)
        self.screen.set_clip(old_clip)

    def _wrap_lines(self, text, font, max_width, max_lines):
        lines = []
        current = ""
        words = str(text).split()
        for word in words:
            candidate = (current + " " + word).strip()
            if font.size(candidate)[0] <= max_width:
                current = candidate
            elif len(lines) < max_lines - 1:
                if current:
                    lines.append(current)
                current = word
            else:
                current = (current + " " + word).strip()
                while current and font.size(current + "...")[0] > max_width:
                    current = current[:-1]
                lines.append(current.rstrip() + "...")
                return lines
        if current:
            lines.append(current)
        return lines[:max_lines]

    def _draw_packet_label(self, text, center_x, center_y, color, max_width):
        lines = self._wrap_lines(text, self.packet_font, max_width - 12, 2)
        line_h = self.packet_font.get_linesize()
        text_width = max(self.packet_font.size(line)[0] for line in lines)
        plate = pygame.Rect(0, 0, text_width + 12, len(lines) * line_h + 6)
        plate.center = (center_x, center_y)
        pygame.draw.rect(self.screen, (250, 251, 248), plate, border_radius=4)
        pygame.draw.rect(self.screen, (222, 226, 220), plate, 1, border_radius=4)
        first_y = plate.centery - (len(lines) * line_h) // 2 + line_h // 2
        for line_i, line in enumerate(lines):
            self._text(line, plate.centerx, first_y + line_i * line_h, color, self.packet_font, center=True)

    def _arrow(self, start, end, color, dashed=False):
        if dashed:
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = max(1, (dx * dx + dy * dy) ** .5)
            ux, uy = dx / length, dy / length
            pos = 0
            while pos < length - 12:
                stop = min(pos + 9, length - 12)
                pygame.draw.line(self.screen, color, (start[0] + ux * pos, start[1] + uy * pos),
                                 (start[0] + ux * stop, start[1] + uy * stop), 2)
                pos += 15
        else:
            pygame.draw.line(self.screen, color, start, end, 2)
        angle = math.atan2(end[1] - start[1], end[0] - start[0])
        points = [end,
              (end[0] - 12 * math.cos(angle - .45), end[1] - 12 * math.sin(angle - .45)),
              (end[0] - 12 * math.cos(angle + .45), end[1] - 12 * math.sin(angle + .45))]
        pygame.draw.polygon(self.screen, color, points)

    def _turn_text(self):
        s = self.session
        if not s or not s.engine:
            return "Waiting for server handshake..."
        if s.closed:
            return "Connection closed"
        if s.awaiting:
            return "Sent. Waiting for server confirmation..."
        if s.engine.duty:
            return "Window closed: %s must send again" % s.engine.turn
        if s.engine.turn == s.side and s.can_act():
            return "YOUR TURN"
        if s.bot is not None and s.engine.turn == "A":
            return "Machine is thinking..."
        return "Waiting for Player %s" % s.engine.turn

    def _update(self):
        if self.state != "game":
            return
        if self.role == "server" and self.accept_q is not None:
            try:
                conn, addr = self.accept_q.get_nowait()
                if conn is None:
                    self.status = "Accept failed: %s" % addr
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
                else:
                    self._start_session(conn)
            except queue.Empty:
                pass
        if self.session:
            self.session.poll()
            if self.session.engine:
                self._update_status()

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

    def _start_from_form(self):
        try:
            port = int(self.port_text)
            limit = int(self.limit_text)
            host = ".".join(str(int(v)) for v in self.host_octets)
            if not (1 <= port <= 65535 and limit >= 0):
                raise ValueError
            if any(not 0 <= int(v) <= 255 for v in self.host_octets):
                raise ValueError
        except ValueError:
            self.status = "Enter a valid IP, port (1-65535), and nonnegative time limit."
            return
        opts = dict(role=self.role, host=host, port=port, mode=self.mode, first=self.first,
                    time_limit=limit, machine_errors=self.machine_errors,
                    machine_pretend=self.machine_pretend, machine_len=int(self.machine_len))
        self._start(opts)

    def _start(self, opts):
        self.opts = opts
        self.role = opts["role"]
        self.port_text = str(opts.get("port", net.DEFAULT_PORT))
        self.status = "Starting server..." if self.role == "server" else "Connecting to server..."
        self.state = "game"
        self.session = None
        self.save_feedback = False
        self.log_lines = []
        self.packet_values = {"seq": "0", "ack": "0", "rwnd": "100", "len": "10"}
        if self.role == "server":
            try:
                self.listener = net.listen(opts["port"])
            except OSError as exc:
                self.status = "Cannot listen: %s" % exc
                self.state = "launcher"
                return
            self.accept_q = queue.Queue()
            net.accept_async(self.listener, self.accept_q)
            self.status = "Listening at %s:%d; waiting for client" % (_local_ip(), opts["port"])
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
        self.session = Session(self.role, conn, mode=o.get("mode", "two"), first=o.get("first", "A"),
                               time_limit=o.get("time_limit", 60), bot_cfg=cfg, debug=self.debug)
        self.session.on_event = self._on_event
        self.session.on_info = self._info
        self.session.on_start = self._update_status
        self.status = "Game started" if self.role == "server" else "Connected"
        if self.role == "server":
            self._info("Game started. Mode: %s. First sender: %s. Time limit: %ss." %
                       ("auto" if o["mode"] == "auto" else "two-player", o["first"], o["time_limit"]))

    def _on_event(self, entries, msgs):
        for entry in entries:
            if entry.kind != "RESULT":
                self.log_lines.append(describe(entry))
                if entry.kind == "PKT" and entry.side != ("A" if self.role == "server" else "B"):
                    p = entry.pkt
                    self.last_packet = "Received: seq=%d ack=%d rwnd=%d len=%d" % (p["seq"], p["ack"], p["rwnd"], p["length"])
        self.log_lines.extend(">> " + msg for msg in msgs)
        self.log_scroll = 0
        self.timeline_scroll = 0
        self.follow_latest = True

    def _info(self, text):
        self.log_lines.append("-- " + text)
        self.status = text

    def _update_status(self):
        if self.session and self.session.engine and self.session.closed:
            self.status = "Connection closed"

    def _send_packet(self):
        if not self.session:
            return
        try:
            vals = {key: int(self.packet_values[key]) for key in ("seq", "ack", "rwnd", "len")}
        except (ValueError, KeyError):
            self.status = "Packet values must be whole numbers."
            return
        error = self.session.act({"kind": "PKT", **vals})
        if error:
            self.status = error

    def _send_error(self):
        if self.session:
            error = self.session.act({"kind": "ERROR"})
            if error:
                self.status = error

    def _apply_limit(self):
        if not self.session:
            return
        try:
            self.session.set_time_limit(int(self.limit_text))
            self._info("Time limit set to %ss." % self.session.time_limit)
        except (ValueError, AttributeError):
            self.status = "Time limit must be a nonnegative whole number."

    def _save(self):
        if not self.session or not self.session.engine:
            self.status = "Timeline is available after the game starts."
            return
        os.makedirs("logs", exist_ok=True)
        base = os.path.join("logs", "timeline_%s_%s" % (self.role, time.strftime("%Y%m%d-%H%M%S")))
        try:
            self.session.export_json(base + ".json")
            with open(base + ".txt", "w", encoding="utf-8") as out:
                out.write("\n".join(self.log_lines) + "\n")
            names = ("A (server%s)" % (", machine" if self.session.mode == "auto" else ""), "B (client)")
            export_png(self.session.engine.timeline_dicts(), base + ".png", names)
            self.status = "Saved graph and log in logs/"
            self.save_feedback = True
            self._toast("Graph and log saved")
        except ImportError:
            self.status = "PNG export needs Matplotlib; JSON and text log saved."
            self._toast("Log saved; PNG export needs Matplotlib", GOLD)

    def _close(self):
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
        self.state = "launcher"
        self.status = "Game closed. Choose a role to start again."
        self._toast("Game closed")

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
        if event.key == pygame.K_RETURN:
            if self.state == "launcher":
                self._start_from_form()
            elif self.focus and self.focus.startswith("pkt_"):
                self._send_packet()
            elif self.state == "game":
                self._send_packet()
            return
        if event.key == pygame.K_TAB:
            direction = -1 if event.mod & pygame.KMOD_SHIFT else 1
            if self.state == "game":
                packet_fields = ["pkt_seq", "pkt_ack", "pkt_rwnd", "pkt_len"]
                current = packet_fields.index(self.focus) if self.focus in packet_fields else -1
                self.focus = packet_fields[(current + direction) % len(packet_fields)]
                self.replace_on_input = True
            elif self.state == "launcher" and self.role == "client":
                current = int(self.focus[-1]) if self.focus and self.focus.startswith("ip") else (0 if direction < 0 else -1)
                self.focus = "ip%d" % ((current + direction) % 4)
                self.replace_on_input = True
            return
        if not self.focus:
            return
        if event.key == pygame.K_BACKSPACE:
            self._edit_field(self.focus, "backspace")
        elif event.unicode.isdigit():
            self._edit_field(self.focus, event.unicode)
        elif event.unicode == "-" and self.focus.startswith("pkt_"):
            self._edit_field(self.focus, "-")

    def _edit_field(self, key, char):
        def edit(value, maximum):
            if char == "backspace":
                self.replace_on_input = False
                return value[:-1]
            if self.replace_on_input:
                value = ""
                self.replace_on_input = False
            if char == "-":
                return "-" if not value else value
            return (value + char)[-maximum:]

        if key.startswith("ip"):
            i = int(key[-1])
            self.host_octets[i] = edit(self.host_octets[i], 3)
        elif key == "port":
            self.port_text = edit(self.port_text, 5)
        elif key == "limit":
            self.limit_text = edit(self.limit_text, 4)
        elif key.startswith("pkt_"):
            name = key[4:]
            val = self.packet_values.get(name, "")
            self.packet_values[name] = edit(val, 9)

    def _wheel(self, amount):
        if self.state == "game":
            if amount < 0:
                self.follow_latest = False
            self.timeline_scroll = max(0, self.timeline_scroll + amount * 35)
            self.log_scroll = max(0, self.log_scroll + amount)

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
        toast = self.small.render(self.toast_text, True, PANEL)
        rect = pygame.Rect(0, 0, min(w - 32, toast.get_width() + 36), 38)
        rect.midtop = (w // 2, 12)
        pygame.draw.rect(self.screen, self.toast_color, rect, border_radius=6)
        self.screen.blit(toast, toast.get_rect(center=rect.center))

    def _toast(self, text, color=GREEN):
        self.toast_text = text
        self.toast_color = color
        self.toast_until = time.monotonic() + 2.0


def run(opts=None, debug=False):
    PygameApp(opts, debug).run()