"""Conservative failures for UART startup, jobs and host identity."""

from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, patch

from qpanel import service
from qpanel.link import LinkError, Panel
from qpanel.machine import Action, Blocked
from qpanel.moon import Printer, identity
from tests.fake import TJC
from tests.test_backend import objects, settings


class Recovery(TestCase):
    def test_driver_declines_fast_before_panel_switch(self):
        class Slow(TJC):
            def set_rate(self, rate):
                if rate == 921600:
                    raise LinkError("Slow UART")
                super().set_rate(rate)

        dev = Slow()
        p = Panel(dev)
        self.assertRaises(LinkError, service.attach, p, 921600)
        self.assertNotIn("baud=921600", dev.log)
        p.restore(True)
        self.assertEqual(dev.values, TJC().values)

    def test_stock_speed_does_not_request_fast_mode(self):
        dev = TJC()
        panel = Panel(dev)
        service.attach(panel, 115200)
        self.assertEqual(dev.rate, 115200)
        self.assertEqual(dev.values["sendxy"], 1)
        self.assertFalse(any(cmd.startswith("baud=") for cmd in dev.log))
        panel.restore(True)
        self.assertEqual(dev.values, TJC().values)
        self.assertTrue(dev.tap)

    def test_fast_fallback_is_temporary(self):
        backend = Mock()
        health = Mock()
        stop = Mock()
        stop.is_set.side_effect = [False, False, False, False, False, True, True]
        with patch(
            "qpanel.service.serve_once",
            side_effect=[service.FastLinkError(), service.FastLinkError(), None],
        ) as serve:
            with self.assertLogs("qidi-panel", level="WARNING"):
                service.run(backend, health, stop, 921600, lambda *args: nullcontext(None))
            self.assertEqual(
                [row.args[-1] for row in serve.call_args_list], [921600, 921600, 115200]
            )
            backend.close.assert_called_once()

    def test_recover_abrupt_fast_session(self):
        dev = TJC()
        dev.rate = 921600
        dev.values.update(baud=921600, bkcmd=3, sendxy=1, dim=40)
        p = Panel(dev)
        service.attach(p, 921600)
        self.assertFalse(dev.tap)
        p.restore(True)
        self.assertTrue(dev.tap)
        self.assertEqual(dev.values, TJC().values)

    def test_unverified_firmware(self):
        class Other(TJC):
            def answer(self, cmd):
                return super().answer(cmd).replace(b",156,", b",157,")

        dev = Other()
        self.assertRaises(LinkError, service.attach, Panel(dev), 115200)
        self.assertEqual(dev.log, ["connect"])
        self.assertEqual(dev.values, TJC().values)

    def test_no_mcu_collision(self):
        cfg = settings()
        cfg["mcu my_board"] = {"serial": "/dev/ttyS1"}
        self.assertFalse(identity(cfg))

    def test_job_same_filename_started_again(self):
        api = Mock()
        api.get.side_effect = lambda path: {
            "/server/info": {"klippy_state": "ready"},
            "/printer/objects/list": {"objects": list(data)},
            "/printer/gcode/help": {},
        }[path]
        data = objects()
        data["print_stats"].update(state="printing", filename="same.gcode", print_duration=340.0)
        api.query.side_effect = (
            lambda q: {"configfile": {"settings": settings()}}
            if "configfile=settings" in q
            else data
        )
        printer = Printer(api)
        old = printer.snapshot()
        data["print_stats"]["print_duration"] = 1.0
        self.assertRaises(
            Blocked, printer.execute, Action("cancel", target=("same.gcode",)), old, printer.epoch
        )
        api.send.assert_not_called()
