"""strings.json, translations/de.json and translations/en.json have the same keys and the same placeholders."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
FILES = {"strings": ROOT / "strings.json", "en": ROOT / "translations" / "en.json", "de": ROOT / "translations" / "de.json"}


def flat(node, prefix=""):
    out = {}
    if isinstance(node, dict):
        for k, v in node.items():
            out.update(flat(v, f"{prefix}.{k}" if prefix else k))
    else:
        out[prefix] = node
    return out


class TranslationKeyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = {k: flat(json.loads(p.read_text(encoding="utf-8"))) for k, p in FILES.items()}

    def test_same_keys(self):
        base = set(self.t["strings"])
        for name in ("en", "de"):
            with self.subTest(file=name):
                self.assertEqual(sorted(set(self.t[name]) ^ base), [])

    def test_same_placeholders(self):
        for key, text in self.t["strings"].items():
            want = sorted(re.findall(r"\{[a-z_]+\}", str(text)))
            for name in ("en", "de"):
                with self.subTest(file=name, key=key):
                    self.assertEqual(sorted(re.findall(r"\{[a-z_]+\}", str(self.t[name].get(key, "")))), want)

    def test_new_texts_of_0_10_2(self):
        for name, t in self.t.items():
            for key in ("options.step.init.data.pv_power_entity", "options.step.init.data.grid_power_entity",
                        "options.step.init.data_description.pv_power_entity", "options.step.init.data_description.grid_power_entity",
                        "entity.sensor.sun_share.name"):
                with self.subTest(file=name, key=key):
                    self.assertTrue(t.get(key))
        self.assertEqual(self.t["de"]["entity.sensor.sun_share.name"], "Sonnenanteil Laden")
        self.assertEqual(self.t["en"]["entity.sensor.sun_share.name"], "Sun share charging")

    def test_hand_choice_of_the_wallbox_l5(self):
        # KONZEPT_ALLE_WALLBOXEN L5: switch and charging current by hand, in every form that asks for a car
        for name, t in self.t.items():
            for step in ("config.step.add_car", "config_subentries.vehicle.step.user", "config_subentries.vehicle.step.reconfigure"):
                for part in ("data", "data_description"):
                    for key in ("wallbox_switch_entity", "wallbox_current_entity"):
                        with self.subTest(file=name, key=f"{step}.{part}.{key}"):
                            self.assertTrue(t.get(f"{step}.{part}.{key}"))
        self.assertEqual(self.t["de"]["config_subentries.vehicle.step.user.data.wallbox_switch_entity"], "Wallbox-Schalter (optional)")


    def test_wallbox_driven_by_services_0_11_0(self):
        fields = ("wallbox_service_current", "wallbox_service_field", "wallbox_service_start", "wallbox_service_stop",
                  "wallbox_service_sensor", "wallbox_service_min_a", "wallbox_service_max_a", "wallbox_service_repeat_s",
                  "wallbox_service_fallback_a")
        for name, t in self.t.items():
            for step in ("config.step.add_car", "config_subentries.vehicle.step.user", "config_subentries.vehicle.step.reconfigure"):
                for part in ("data", "data_description"):
                    for key in fields:
                        with self.subTest(file=name, key=f"{step}.{part}.{key}"):
                            self.assertTrue(t.get(f"{step}.{part}.{key}"))
            for err in ("field_format", "service_pair", "service_missing", "amps_min_above_max"):
                for base in ("config.error", "config_subentries.vehicle.error"):
                    with self.subTest(file=name, key=f"{base}.{err}"):
                        self.assertTrue(t.get(f"{base}.{err}"))
        # no maker named in the texts of the form (only the docs and the compatibility list name them)
        for name, t in self.t.items():
            for key, text in t.items():
                if "wallbox_service" in key:
                    with self.subTest(file=name, key=key):
                        self.assertNotIn("keba", str(text).lower())


class ContactFieldTests(unittest.TestCase):
    """0.11.0: the voluntary contact field of the action 'Send feedback' says what it is for and that it is not passed on."""

    def test_contact_field_texts(self):
        t = {k: flat(json.loads(p.read_text(encoding="utf-8"))) for k, p in FILES.items()}
        for name, needles in (("strings", ("answer", "follow-up questions", "never passed on", "never published",
                                           "Without a contact no answer is possible")),
                              ("en", ("answer", "follow-up questions", "never passed on", "never published",
                                      "Without a contact no answer is possible")),
                              ("de", ("Antwort", "Rückfragen", "nicht weitergegeben", "nicht veröffentlicht",
                                      "Ohne Kontakt ist keine Antwort möglich"))):
            with self.subTest(file=name):
                text = t[name]["services.send_feedback.fields.contact.name"] + " " + \
                    t[name]["services.send_feedback.fields.contact.description"]
                for n in needles:
                    self.assertIn(n, text)


if __name__ == "__main__":
    unittest.main()
