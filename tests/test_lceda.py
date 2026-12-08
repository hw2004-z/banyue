import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from banyue.lceda import Envelope, extract_json  # noqa: E402


class ExtractJsonTests(unittest.TestCase):
    def test_plain_envelope(self):
        payload = extract_json('{"ok": true, "value": "1"}')
        self.assertEqual(payload, {"ok": True, "value": "1"})

    def test_envelope_after_log_lines(self):
        text = '[CLI] starting\n[CLI] bootstrapping\n{"ok": true, "value": {"mode": "OFFLINE"}}'
        payload = extract_json(text)
        self.assertEqual(payload["value"]["mode"], "OFFLINE")

    def test_returns_none_when_no_json(self):
        self.assertIsNone(extract_json("no json here"))


class EnvelopeTests(unittest.TestCase):
    def test_from_payload(self):
        envelope = Envelope.from_payload(
            {"ok": True, "value": 3, "logs": ["a"], "durationMs": 12}
        )
        self.assertTrue(envelope.ok)
        self.assertEqual(envelope.value, 3)
        self.assertEqual(envelope.duration_ms, 12)

    def test_rejects_non_envelope(self):
        with self.assertRaises(ValueError):
            Envelope.from_payload({"value": 3})


if __name__ == "__main__":
    unittest.main()
