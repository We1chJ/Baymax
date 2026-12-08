"""Runs a Face over time and handles commands.

Commands (from the keyboard, or as UDP text to 127.0.0.1:PORT):
    state wink | shape pebble | color ink | expression shy | expression none
    paper #ffffff | cycle on | cycle off
"""
import socket
import time

from .face import COLORS, EXPRESSIONS, SEQUENCE, SHAPES, STATE_BY_ID, Face

DEFAULT_PORT = 5010


class App:
    def __init__(self, size, state="idle", shape="circle", color="ink", expr=None, paper="#f9f9f9",
                 view=120.0, cycle=False, port=DEFAULT_PORT, breathe=False):
        self.face = Face(size=size, state=state, shape=shape, color=color, expression=expr,
                         paper=paper, view=view, breathe=breathe)
        self.start = time.monotonic()
        self.cycle = cycle
        self.cycle_next = 0.0
        self.sock = None
        if port:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.bind(("127.0.0.1", port))
            self.sock.setblocking(False)

    def now(self):
        return time.monotonic() - self.start

    def render(self):
        now = self.now()
        if self.cycle and now >= self.cycle_next:
            nxt = SEQUENCE[(SEQUENCE.index(self.face.state) + 1) % len(SEQUENCE)]
            self.face.set_state(nxt, now)
            self.cycle_next = now + STATE_BY_ID[nxt].duration
        return self.face.frame(now)

    def describe(self):
        f = self.face
        return (f"state={f.state} shape={f.shape_name} color={f.color_name} "
                f"expression={f.expression_name or '-'}{' (cycling)' if self.cycle else ''}")

    # --- commands ------------------------------------------------------------
    def command(self, text):
        parts = text.strip().split()
        if len(parts) != 2:
            print(f"ignored command: {text!r}")
            return
        what, value = parts[0].lower(), parts[1]
        now = self.now()
        try:
            if what == "state":
                self.face.set_state(value, now)
            elif what == "shape":
                self.face.set_shape(value, now)
            elif what in ("color", "colour"):
                self.face.set_color(value)
            elif what == "paper":
                self.face.set_paper(value)
            elif what == "expression":
                self.face.set_expression(value, now)
            elif what == "cycle":
                self.cycle = value == "on"
                self.cycle_next = now
            else:
                print(f"unknown command: {what}")
                return
        except ValueError as err:
            print(err)
            return
        print(self.describe())

    def poll_commands(self):
        if not self.sock:
            return
        while True:
            try:
                data, _ = self.sock.recvfrom(1024)
            except BlockingIOError:
                return
            self.command(data.decode(errors="replace"))

    def handle_key(self, key):
        """Mac window shortcuts: step through states, expressions, shapes, colours."""
        def step(names, current):
            names = list(names)
            return names[(names.index(current) + 1) % len(names)] if current in names else names[0]

        if key in ("Right", "Left"):
            i = SEQUENCE.index(self.face.state) + (1 if key == "Right" else -1)
            self.command(f"state {SEQUENCE[i % len(SEQUENCE)]}")
        elif key == "e":
            self.command(f"expression {step(EXPRESSIONS, self.face.expression_name)}")
        elif key == "s":
            self.command(f"shape {step(SHAPES, self.face.shape_name)}")
        elif key == "c":
            self.command(f"color {step(COLORS, self.face.color_name)}")


def send(text, port=DEFAULT_PORT):
    """Send one command to a running face."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(text.encode(), ("127.0.0.1", port))
