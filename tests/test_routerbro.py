"""Run from the app folder:  python3 -m unittest discover tests"""

import copy
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from routerbro.kumo_client import KumoClient
from routerbro.net import RouterError
from routerbro.show import ShowError, join_name, show_from_videohub_text, split_name, validate_show
from routerbro.transfer import read_show, send_show
from routerbro.videohub_client import VideohubClient
from tools.fake_kumo import make_fake_kumo
from tools.fake_videohub import make_fake_videohub

NO_BACKUP = lambda show: "b"


class RouterTest(unittest.TestCase):
    def serve(self, fake):
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        self.addCleanup(fake.server_close)
        self.addCleanup(fake.shutdown)

    def kumo(self, size=16, **kw):
        fake = make_fake_kumo(size, **kw)
        self.serve(fake)
        client = KumoClient(f"127.0.0.1:{fake.server_port}", set_delay=0)
        self.addCleanup(client.close)
        return fake, client

    def videohub(self, inputs=10, outputs=None):
        fake = make_fake_videohub(inputs, outputs)
        self.serve(fake)
        client = VideohubClient(f"127.0.0.1:{fake.server_address[1]}")
        self.addCleanup(client.close)
        return fake, client


class KumoTest(RouterTest):
    def test_round_trip_sends_only_differences(self):
        for size in (16, 32):
            fake, client = self.kumo(size)
            show, warnings = read_show(client)
            self.assertEqual((len(show["sources"]), warnings), (size, []))
            validate_show(show)
            show["sources"][-1].update(line1="Café & 50%", line2="", color=7)
            show["destinations"][-1].update(line1="LED Wall", color=1, route=3)
            backups = []
            log = send_show(client, show, True, True, lambda s: backups.append(s) or "b")
            self.assertIn("✓ Checked", log[-1])
            self.assertEqual(len(fake.writes), 4)   # 3 name lines and 1 route; colours never go
            self.assertEqual(fake.writes[-1], (f"eParamID_XPT_Destination{size}_Status", "3"))
            self.assertFalse(any("Button_Settings" in p for p, _ in fake.writes))
            self.assertEqual(backups[0]["destinations"][-1]["route"], size)
            show["sources"][-1]["color"] = show["destinations"][-1]["color"] = None
            self.assertEqual(read_show(client)[0], show)

    def test_tick_boxes_and_leave_alone(self):
        fake, client = self.kumo()
        show, _ = read_show(client)
        for b in show["destinations"]:
            b.update(line1="X", route=None)
        send_show(client, show, False, True, NO_BACKUP)
        self.assertEqual(fake.writes, [])

    def test_bigger_show_sends_what_fits(self):
        _, client32 = self.kumo(32)
        show, _ = read_show(client32)
        show["sources"][0]["line1"] = "Cam"
        show["destinations"][0]["route"] = 20   # no source 20 on a 16
        show["destinations"][1]["route"] = 5
        fake16, client16 = self.kumo(16)
        log = send_show(client16, show, True, True, NO_BACKUP)
        self.assertTrue(any("Sources 17–32" in line for line in log))
        self.assertTrue(any("Destination 1 is fed by source 20" in line for line in log))
        self.assertEqual(fake16.writes, [("eParamID_XPT_Source1_Line_1", "Cam"),
                                         ("eParamID_XPT_Destination2_Status", "5")])

    def test_change_that_does_not_stick_is_reported(self):
        fake, client = self.kumo()
        show, _ = read_show(client)
        show["destinations"][0]["route"] = 5
        client.set = lambda *_: True
        self.assertIn("didn't take", send_show(client, show, True, True, NO_BACKUP)[-1])

    def test_size_without_model_name(self):
        for size in (16, 32):
            fake, client = self.kumo(size)
            del fake.params["eParamID_KumoProductID"]
            self.assertEqual(client.detect_size(), (size, size))
        _, client = self.kumo(64)
        with self.assertRaisesRegex(RouterError, "only"):
            client.detect_size()

    def test_login_page_is_explained(self):
        _, client = self.kumo(login=True)
        with self.assertRaisesRegex(RouterError, "password"):
            client.detect_size()


class VideohubTest(RouterTest):
    def test_read(self):
        fake, client = self.videohub(10)
        fake.state["INPUT LABELS:"][2] = "Front of House Left Side"
        show, warnings = read_show(client)
        self.assertEqual((len(show["sources"]), len(show["destinations"]), warnings), (10, 10, []))
        self.assertEqual(client.model(), "Blackmagic Videohub 10x10 12G")
        self.assertEqual((show["sources"][2]["line1"], show["sources"][2]["line2"]),
                         ("Front of House", "Left Side"))
        self.assertEqual([d["route"] for d in show["destinations"]], list(range(1, 11)))
        validate_show(show)

    def test_kumo_show_on_videohub(self):
        """A 16 KUMO show sent to a 10x10: names joined, only 1–10 sent, colours ignored."""
        _, kumo = self.kumo(16)
        show, _ = read_show(kumo)
        show["sources"][0].update(line1="Camera", line2="1", color=3)
        show["destinations"][3].update(line1="LED", line2="Wall", route=2)
        show["destinations"][4]["route"] = 14
        fake, client = self.videohub(10)
        log = send_show(client, show, True, True, NO_BACKUP)
        self.assertIn("✓ Checked", log[-1])
        self.assertEqual(fake.state["INPUT LABELS:"][0], "Camera 1")
        self.assertEqual(fake.state["OUTPUT LABELS:"][3], "LED Wall")
        self.assertEqual(fake.state["INPUT LABELS:"][4], "Source 5")
        self.assertEqual(fake.state["VIDEO OUTPUT ROUTING:"][3], "1")
        self.assertEqual(fake.state["VIDEO OUTPUT ROUTING:"][4], "4")   # 14 doesn't exist: unchanged
        self.assertTrue(any("Sources 11–16" in line for line in log))
        self.assertTrue(any("source 14" in line for line in log))

    def test_second_send_sends_nothing(self):
        fake, client = self.videohub(10)
        show, _ = read_show(client)
        show["sources"][9].update(line1="Front of House", line2="Left")
        send_show(client, show, True, True, NO_BACKUP)
        fake.writes.clear()
        again = VideohubClient(f"127.0.0.1:{fake.server_address[1]}")   # like the next button press
        self.addCleanup(again.close)
        log = send_show(again, show, True, True, NO_BACKUP)
        self.assertIn("already matches", log[-1])
        self.assertEqual(fake.writes, [])

    def test_locked_output_is_skipped(self):
        fake, client = self.videohub(10)
        fake.state["VIDEO OUTPUT LOCKS:"][2] = "L"
        show, _ = read_show(client)
        show["destinations"][2]["route"] = 7
        show["destinations"][3]["route"] = 7
        log = send_show(client, show, False, True, NO_BACKUP)
        self.assertTrue(any("Destination 3 is locked" in line for line in log))
        self.assertEqual(fake.writes, [("VIDEO OUTPUT ROUTING:", 3, "6")])

    def test_nothing_listening(self):
        fake, client = self.videohub(10)
        port = fake.server_address[1]
        fake.shutdown()
        fake.server_close()
        with self.assertRaises(RouterError):
            VideohubClient(f"127.0.0.1:{port}").detect_size()


class ShowTest(RouterTest):
    def test_names_split_and_join(self):
        self.assertEqual(split_name("Cam 1"), ("Cam 1", "", False))
        self.assertEqual(split_name("Camera 1"), ("Camera", "1", False))
        self.assertEqual(split_name("Front of House Left"), ("Front of", "House Left", False))
        self.assertTrue(split_name("x" * 45)[2])
        for name in ("Camera 1", "Front of House Left", "Stage Left Wide Shot Camera"):
            self.assertEqual(join_name(*split_name(name)[:2]), name)

    def test_videohub_loader_text_file(self):
        text = ("INPUT LABELS:\n0 CAM 1\n1 A very long name that will not fit at all ok\n\n"
                "OUTPUT LABELS:\n0 PGM\n1 REC\n\nVIDEO OUTPUT ROUTING:\n0 1\n1 0\n\n")
        show, warnings = show_from_videohub_text(text, "Old show")
        show = validate_show(show)
        self.assertEqual((len(show["sources"]), len(show["destinations"])), (2, 2))
        self.assertEqual(show["sources"][0]["line1"], "CAM 1")
        self.assertEqual([d["route"] for d in show["destinations"]], [2, 1])
        self.assertEqual(len(warnings), 1)
        with self.assertRaises(ShowError):
            show_from_videohub_text("hello", "x")

    def test_kumo_flow_show_still_opens(self):
        old = {"app": "kumo-flow", "version": 1, "name": "Old", "size": 16,
               "sources": [{"line1": "S", "line2": "", "color": None}] * 16,
               "destinations": [{"line1": "D", "line2": "", "color": 2, "route": 3}] * 16}
        show = validate_show(old)
        self.assertEqual((show["app"], show["destinations"][0]["route"]), ("routerbro", 3))

    def test_router_model_is_kept(self):
        base = {"app": "routerbro", "version": 2, "name": "Pre-built",
                "sources": [{"line1": "S", "line2": "", "color": None}] * 10,
                "destinations": [{"line1": "D", "line2": "", "color": None, "route": None}] * 10}
        self.assertEqual(validate_show({**base, "router": "vh-10x10"})["router"], "vh-10x10")
        self.assertNotIn("router", validate_show(base))
        self.assertNotIn("router", validate_show({**base, "router": 5}))

    def test_bad_shows_are_refused(self):
        _, client = self.kumo()
        good, _ = read_show(client)
        for key, value in (("route", 17), ("route", True), ("color", 10), ("line1", "x" * 21), ("line1", '24" TV')):
            bad = copy.deepcopy(good)
            bad["destinations"][0][key] = value
            with self.assertRaises(ShowError):
                validate_show(bad)


if __name__ == "__main__":
    unittest.main()
