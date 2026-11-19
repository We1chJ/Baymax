"""Ties engine, renderer and commands together.

Commands (from the keyboard, or as UDP text to 127.0.0.1:PORT):
    state wink | shape pebble | color ink | expression shy | expression none
    paper #ffffff | cycle on | cycle off
"""
import socket
import time

from .engine import BotEngine
from .expressions import EXPRESSIONS, expression
from .render import Renderer
from .skins import COLORS, SHAPES, color_hex, shape_radii
from .states import SEQUENCE, STATE_BY_ID

DEFAULT_PORT = 5005


class App:
    def __init__(self, size, state="idle", shape="circle", color="ink", expr=None, paper="#f9f9f9",
                 view=120.0, cycle=False, port=DEFAULT_PORT, breathe=False):
        if state not in STATE_BY_ID:
            raise ValueError(f"unknown state {state!r}; choose from {', '.join(STATE_BY_ID)}")
        self.start = time.monotonic()
        self.engine = BotEngine(initial=state, breathe=breathe)
        self.renderer = Renderer(size=size, color=color_hex(color), paper=paper, view=view)
        self.shape_name, self.color_name, self.expr_name = shape, color, expr
        self.cycle = cycle
        self.cycle_next = 0.0
        if shape != "circle":
            self.engine.set_shape(shape_radii(shape), 0.0)
        if expr:
            self.engine.set_expression(expression(expr), 0.0)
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
            i = (SEQUENCE.index(self.engine.state) + 1) % len(SEQUENCE)
            self.engine.set_state(SEQUENCE[i], now)
            self.cycle_next = now + STATE_BY_ID[SEQUENCE[i]].duration
        return self.renderer.draw(self.engine.sample(now))

    def describe(self):
        return (f"state={self.engine.state} shape={self.shape_name} color={self.color_name} "
                f"expression={self.expr_name or '-'}{' (cycling)' if self.cycle else ''}")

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
                self.engine.set_state(value, now)
            elif what == "shape":
                self.engine.set_shape(shape_radii(value), now)
                self.shape_name = value
            elif what in ("color", "colour"):
                self.renderer.color = color_hex(value)
                self.color_name = value
            elif what == "paper":
                self.renderer.paper = color_hex(value)
            elif what == "expression":
                self.engine.set_expression(None if value == "none" else expression(value), now)
                self.expr_name = None if value == "none" else value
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
            i = SEQUENCE.index(self.engine.state) + (1 if key == "Right" else -1)
            self.command(f"state {SEQUENCE[i % len(SEQUENCE)]}")
        elif key == "e":
            self.command(f"expression {step(EXPRESSIONS, self.expr_name)}")
        elif key == "s":
            self.command(f"shape {step(SHAPES, self.shape_name)}")
        elif key == "c":
            self.command(f"color {step(COLORS, self.color_name)}")


def send(text, port=DEFAULT_PORT):
    """Send one command to a running face."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(text.encode(), ("127.0.0.1", port))
