"""Run or capture the panel locally. The simulator never opens a network or serial port."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from qpanel.controller import Controller
from qpanel.link import Touch
from qpanel.thumbnail import commands
from qpanel.ui import compose

from .demo import Demo
from .render import Display


class Simulator:
    def __init__(self):
        self.backend = Demo()
        self.reset()

    def reset(self):
        self.backend.status = self.backend.start
        self.backend.last = time.monotonic()
        self.backend.results.clear()
        self.c = Controller(self.backend)
        self.frame = None
        self.photo = None
        self.draw = Display()
        self.render()

    def render(self):
        self.c.tick()
        f = compose(self.c)
        ops, full = f.delta(self.frame)
        image = f.photo
        key = image[:3] if image else None
        if self.photo and image and not full and not f.keeps_photo(self.frame):
            ops.extend(f.parts["photo"])
        if image and not f.keeps_photo(self.frame):
            ops.extend(commands(image[3], *image[4]))
        self.photo = key
        self.frame = f
        if ops:
            self.draw.paint(ops)
        return bool(ops)

    def event(self, x, y, down, when=None):
        label = self.c.touch(
            Touch(x, y, down, time.monotonic() if when is None else when), self.frame
        )
        if not down:
            self.render()
        return label

    def tap(self, label):
        active = next(h for h in self.frame.hits if h.label == label)
        x, y, w, h = active.box
        x += w // 2
        y += h // 2
        t = max(self.c.last_release + 0.7, time.monotonic())
        self.event(x, y, True, t)
        if self.event(x, y, False, t + 0.08) != label:
            raise RuntimeError("Tap rejected")

    def job(self, n):
        self.reset()
        self.tap("Print")
        self.tap(self.backend.files[n].name)
        self.tap("Start print")
        self.tap("Start print")
        self.c.last_release = -1
        self.c.banner = ""
        self.render()


def capture(path):
    path = Path(path)
    sim = Simulator()

    def save(name):
        sim.c.clock = "8:45 AM"
        sim.render()
        if sim.draw.warnings or sim.frame.cuts:
            raise ValueError((sim.draw.warnings, sim.frame.cuts))
        sim.draw.save(path / (name + ".png"))

    save("home")
    sim.tap("Print")
    save("files")
    sim.tap(sim.backend.files[0].name)
    save("preview")
    sim.job(0)
    save("job")
    sim.job(1)
    sim.tap("Objects")
    sim.tap("Part 5")
    save("objects")
    sim.tap("Skip object")
    save("skip")
    sim.tap("Go back")
    sim.tap("Home")
    sim.tap("More")
    sim.tap("Fans")
    save("fans")
    sim.tap("Blower >")
    save("probe-during-print")
    sim.reset()
    sim.tap("More")
    sim.tap("Bed mesh")
    save("mesh")
    sim.reset()
    sim.tap("Move")
    save("move")
    sim.job(3)
    sim.tap("Objects")
    save("mixed")
    sim.tap("Part 2")
    save("second-part")
    sim.tap("Part 3")
    save("third-part")
    sim.reset()
    sim.backend.mode = "VIEW"
    sim.render()
    save("view")
    print("Captured", len(list(path.glob("*.png"))), "screen renders")


def desktop(check=False):
    import tkinter as tk

    from PIL import ImageEnhance, ImageTk

    root = tk.Tk()
    root.withdraw()
    root.title("QIDI Panel  |  Offline demo")
    root.resizable(False, False)
    root.configure(bg="#0e151e")
    sim = Simulator()
    canvas = tk.Canvas(root, width=800, height=480, highlightthickness=0, bd=0, cursor="hand2")
    canvas.pack()
    surface = canvas.create_image(0, 0, anchor="nw")

    def refresh():
        raw = sim.draw.im
        if sim.c.brightness != 100:
            raw = ImageEnhance.Brightness(raw).enhance(sim.c.brightness / 100.0)
        canvas.picture = ImageTk.PhotoImage(raw)
        canvas.itemconfigure(surface, image=canvas.picture)

    def event(e, down):
        sim.event(e.x, e.y, down)
        if not down:
            refresh()

    def tick():
        if sim.render():
            refresh()
        root.after(220, tick)

    def jump(n):
        if n is None:
            sim.reset()
        else:
            sim.job(n)
            if n in (1, 3):
                sim.c.go("objects")
                sim.render()
        refresh()

    def back(_):
        if sim.c.page != "home" or sim.c.confirm:
            sim.c.back()
            sim.render()
            refresh()

    canvas.bind("<ButtonPress-1>", lambda e: event(e, True))
    canvas.bind("<ButtonRelease-1>", lambda e: event(e, False))
    canvas.bind("<Leave>", lambda e: setattr(sim.c, "pressed", None))
    root.bind("<Escape>", back)
    root.bind("<Home>", lambda e: jump(None))
    root.bind("1", lambda e: jump(0))
    root.bind("2", lambda e: jump(1))
    root.bind("3", lambda e: jump(3))
    tools = tk.Frame(root, bg="#080f16")
    tools.pack(fill="x")
    tk.Label(
        tools, text="Offline demo", fg="#ffba64", bg="#080f16", font=("Segoe UI", 11, "bold")
    ).pack(side="left", padx=15, pady=12)
    for label, index in [
        ("Reset", None),
        ("Simulate print", 0),
        ("10-part bed", 1),
        ("Mixed plate", 3),
    ]:
        tk.Button(
            tools,
            text=label,
            command=lambda n=index: jump(n),
            fg="#eef4fc",
            bg="#203043",
            activebackground="#345068",
            activeforeground="white",
            cursor="hand2",
            relief="flat",
            bd=0,
            font=("Segoe UI", 10),
            padx=15,
            pady=5,
        ).pack(side="right", padx=6, pady=9)
    refresh()
    if check:
        root.update_idletasks()
        event(type("Tap", (), dict(x=606, y=414))(), True)
        event(type("Tap", (), dict(x=606, y=414))(), False)
        assert sim.c.page == "files"
        jump(1)
        assert sim.c.page == "objects" and len(sim.c.s.objects) == 10
        assert sim.frame.photo
        jump(3)
        assert sim.c.page == "objects" and len(sim.c.s.objects) == 3
        before = sim.frame.photo
        sim.tap("Next >")
        assert before and sim.frame.photo and before[3] != sim.frame.photo[3]
        jump(None)
        assert sim.c.page == "home"
        root.destroy()
        print("Desktop UI tested without displaying a window")
        return
    root.deiconify()
    tick()
    root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    if options.capture:
        capture(options.capture)
    else:
        desktop(options.check)
