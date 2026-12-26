import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import refresh_letterboxd as lb


def snapshot(path):
    return json.loads(path.read_text(encoding="utf-8")[len(lb.PREFIX):].rstrip(";\n"))


def page(start, end, day=21):
    return f"As of December {day}, 2026." + "".join(
        f'<div data-item-slug="film-{i}" data-list-index="{i}"></div>' for i in range(start, end))


class Accolades(unittest.TestCase):
    def test_snapshot_memberships(self):
        data = snapshot(lb.FILE)
        for key, n in (("nominee", 621), ("winner", 98), ("sight-sound", 264), ("letterboxd", 250)):
            ids = data[key]
            self.assertEqual(len(ids), n)
            self.assertEqual(sorted(set(ids)), ids)
            for value in ids:
                self.assertRegex(value, r"^tt\d{7,}$")
        self.assertTrue(set(data["winner"]) <= set(data["nominee"]))
        self.assertIn("tt0068646", data["winner"])  # The Godfather
        self.assertIn("tt0110912", data["nominee"])  # Pulp Fiction
        self.assertNotIn("tt0110912", data["winner"])
        # The 1996 and 2004 films titled Crash have different distinctions.
        self.assertIn("tt0115964", data["sight-sound"])
        self.assertNotIn("tt0375679", data["sight-sound"])
        self.assertIn("tt0375679", data["winner"])
        self.assertNotIn("tt0115964", data["nominee"])

    def test_top_250_only_and_single_edition(self):
        pages = [page(0, 100), page(100, 200), page(200, 300)]
        date, slugs = lb.selection(pages)
        self.assertEqual(date, "2026-12-21")
        self.assertEqual(slugs, [f"film-{i}" for i in range(250)])
        for invalid in (pages[:2], pages[:2] + [page(200, 300, 22)], pages + pages[:1]):
            with self.assertRaises(ValueError):
                lb.selection(invalid)

    def working_copy(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "accolades.js"
        data = snapshot(lb.FILE)
        path.write_text(lb.FILE.read_text().replace(data["letterboxdDate"], "2026-12-21"), encoding="utf-8")
        return path

    def test_failed_mapping_keeps_previous_snapshot(self):
        path = self.working_copy()
        before = path.read_bytes()
        missing = {"results": {"bindings": []}}
        with patch.object(lb, "fetch_pages", return_value=[page(0, 300, 28)]), \
             patch.object(lb, "read_json", return_value=missing), self.assertRaisesRegex(ValueError, "Missing or ambiguous"):
            lb.refresh(path, date(2026, 12, 29))
        self.assertEqual(path.read_bytes(), before)

    def test_older_stale_and_future_editions_stop_before_lookups(self):
        path = self.working_copy()
        before = path.read_bytes()
        for day, today in [(20, date(2026, 12, 22)), (21, date(2027, 1, 5)), (31, date(2026, 12, 29))]:
            with self.subTest(day=day), patch.object(lb, "fetch_pages", return_value=[page(0, 300, day)]), \
                 patch.object(lb, "imdb_ids") as lookup, self.assertRaises(ValueError):
                lb.refresh(path, today)
            lookup.assert_not_called()
            self.assertEqual(path.read_bytes(), before)

    def test_refresh_keeps_other_lists_and_repeated_check_is_a_noop(self):
        path = self.working_copy()
        summary = path.with_suffix(".md")
        expected = snapshot(path)
        expected["letterboxd"] = sorted(expected["letterboxd"][1:] + ["tt999999999"])
        expected["letterboxdDate"] = "2026-12-28"
        with patch.object(lb, "fetch_pages", return_value=[page(0, 300, 28)]), \
             patch.object(lb, "imdb_ids", return_value=expected["letterboxd"]), \
             patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}):
            lb.refresh(path, date(2026, 12, 29))
            self.assertEqual(snapshot(path), expected)
            with patch.object(lb.os, "replace") as replace:
                lb.refresh(path, date(2027, 1, 5))
                replace.assert_not_called()
        self.assertIn("1 added, 1 removed", summary.read_text())
        self.assertIn("0 added, 0 removed", summary.read_text())
