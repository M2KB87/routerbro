"""Live control against the fake routers. Run from the app folder:  python3 -m unittest discover tests"""

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from routerbro import live as live_module
from routerbro.kumo_client import KumoClient
from routerbro.live import LiveSession
from routerbro.net import RouterError
from routerbro.videohub_client import VideohubClient
from tests.test_routerbro import RouterTest

live_module.KUMO_POLL = 0.05
live_module.RETRY_EVERY = 0.2


def until(check, timeout=8):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return False


class LiveTest(RouterTest):
    def session(self, brand, port):
        def make(b, ip):
            if b == "KUMO":
                return KumoClient(ip, set_delay=0)
            return VideohubClient(ip)
        backups = []
        live = LiveSession(make, backups.append)
        self.addCleanup(live.disconnect)
        live.connect(brand, f"127.0.0.1:{port}")
        self.assertTrue(until(lambda: live.snapshot()["status"] == "live"), live.snapshot()["message"])
        return live, backups

    def log_text(self, live):
        return "\n".join(line["text"] for line in live.snapshot()["log"])


class KumoLiveTest(LiveTest):
    def test_route_and_change_elsewhere(self):
        fake = self.kumo(16)[0]
        live, _ = self.session("KUMO", fake.server_port)
        snap = live.snapshot()
        self.assertEqual((len(snap["sources"]), snap["routes"][2], snap["sources"][4]), (16, 3, ["Source", "5"]))
        self.assertEqual(live.route(3, 5), 5)
        self.assertEqual(fake.params["eParamID_XPT_Destination3_Status"], "5")
        self.assertIn("Destination 3 (Destin 3) ← Source 5 (Source 5)", self.log_text(live))
        live.route(4, 2, names={"destination": "LED WALL", "source": "CAM 2"})
        self.assertIn("Destination 4 (LED WALL) ← Source 2 (CAM 2)", self.log_text(live))
        fake.params["eParamID_XPT_Destination7_Status"] = "1"   # someone on the front panel
        self.assertTrue(until(lambda: live.snapshot()["routes"][6] == 1))
        self.assertIn("Destination 7 (Destin 7) ← Source 1 (Source 1)  · changed outside", self.log_text(live))
        self.assertNotIn("Destination 3 (Destin 3) ← Source 5 (Source 5)  · changed outside", self.log_text(live))

    def test_rename_elsewhere_shows_up(self):
        fake = self.kumo(16)[0]
        live, _ = self.session("KUMO", fake.server_port)
        fake.params["eParamID_XPT_Source2_Line_1"] = "CAM"
        self.assertTrue(until(lambda: live.snapshot()["sources"][1] == ["CAM", "2"]))
        self.assertIn('Source 2 renamed on the router: "Source 2" → "CAM 2"', self.log_text(live))

    def test_send_names(self):
        fake = self.kumo(16)[0]
        live, backups = self.session("KUMO", fake.server_port)
        show = live.as_show()
        show["sources"][0].update(line1="CAM", line2="A")
        self.assertEqual(live.send_names(show), 2)
        self.assertEqual(fake.params["eParamID_XPT_Source1_Line_1"], "CAM")
        self.assertEqual(live.snapshot()["sources"][0], ["CAM", "A"])
        self.assertEqual(len(backups), 1)
        time.sleep(0.5)   # a full round of name checks: our own rename isn't "someone else"
        self.assertNotIn("renamed on the router", self.log_text(live))
        self.assertEqual(live.send_names(show), 0)

    def test_bad_requests(self):
        fake = self.kumo(16)[0]
        live, _ = self.session("KUMO", fake.server_port)
        for d, s in ((17, 1), (1, 0), ("1", 2)):
            with self.assertRaises(RouterError):
                live.route(d, s)
        live.disconnect()
        with self.assertRaises(RouterError):
            live.route(1, 1)

    def test_wrong_ip_stops(self):
        live = LiveSession(lambda b, ip: KumoClient(ip, timeout=0.5))
        live.connect("KUMO", "127.0.0.1:1")
        self.assertTrue(until(lambda: live.snapshot()["status"] == "off"))
        self.assertIn("Couldn't connect", self.log_text(live))


class VideohubLiveTest(LiveTest):
    def test_route_and_changes_from_others(self):
        fake = self.videohub(10)[0]
        live, _ = self.session("Videohub", fake.server_address[1])
        self.assertEqual(live.snapshot()["sources"][0], ["Input 1"])
        self.assertEqual(live.route(2, 9), 9)
        self.assertEqual(fake.state["VIDEO OUTPUT ROUTING:"][1], "8")
        fake.change("VIDEO OUTPUT ROUTING:", 4, "0")
        fake.change("INPUT LABELS:", 2, "GFX")
        fake.change("VIDEO OUTPUT LOCKS:", 6, "L")
        self.assertTrue(until(lambda: live.snapshot()["routes"][4] == 1 and live.snapshot()["locked"] == [7]
                              and live.snapshot()["sources"][2] == ["GFX"]))
        log = self.log_text(live)
        self.assertIn("Destination 5 (Output 5) ← Source 1 (Input 1)  · changed outside", log)
        self.assertNotIn("Destination 2 (Output 2) ← Source 9 (Input 9)  · changed", log)
        self.assertIn("locked by someone else", log)
        with self.assertRaises(RouterError):
            live.route(7, 1)

    def test_lost_and_back(self):
        fake = self.videohub(10)[0]
        live, _ = self.session("Videohub", fake.server_address[1])
        fake.drop_everyone()
        self.assertTrue(until(lambda: live.snapshot()["status"] == "lost"))
        with self.assertRaises(RouterError):
            live.route(1, 1)
        self.assertTrue(until(lambda: live.snapshot()["status"] == "live"))
        self.assertIn("Back online", self.log_text(live))

    def test_send_names_as_one_label(self):
        fake = self.videohub(10)[0]
        live, _ = self.session("Videohub", fake.server_address[1])
        show = live.as_show()
        show["destinations"][0].update(line1="LED", line2="WALL")
        self.assertEqual(live.send_names(show), 1)
        self.assertEqual(fake.state["OUTPUT LABELS:"][0], "LED WALL")
        self.assertTrue(until(lambda: live.snapshot()["destinations"][0] == ["LED WALL"]))
        time.sleep(0.3)
        self.assertNotIn("renamed on the router", self.log_text(live))


if __name__ == "__main__":
    unittest.main()
