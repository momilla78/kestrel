"""The offline demo runs end to end on recorded data, with no network and no AWS."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kestrel import demo, http


class Demo(unittest.TestCase):
    def test_runs_offline_and_builds_the_page(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(http, "_get", side_effect=AssertionError("no network in the demo")), \
                mock.patch("sys.argv", ["demo", "--page", str(Path(d) / "page.html")]), \
                contextlib.redirect_stdout(out):
            self.assertEqual(demo.main(), 0)
            page = (Path(d) / "page.html").read_text(encoding="utf-8")
        text = out.getvalue()
        self.assertIn("12 companies, 6 offers", text)  # register and research candidates of the demo
        self.assertIn('"name": "Quillmarsh"', page)
        self.assertIn("2 dedupe     14 unique (1 duplicate)", text)
        self.assertIn("2 Apply, 2 Consider, 2 Discard", text)
        self.assertIn("fluent Dutch required: screening capped at 40", text)
        self.assertIn("Spanish asked for", text)


if __name__ == "__main__":
    unittest.main()
