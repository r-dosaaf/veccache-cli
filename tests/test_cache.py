import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from veccache import VectorCache, content_hash, normalize_text
from veccache.cli import main, parse_vector


class HashTest(unittest.TestCase):
    def test_whitespace_is_ignored(self):
        self.assertEqual(content_hash("a  b"), content_hash(" a b "))

    def test_model_changes_the_key(self):
        self.assertNotEqual(content_hash("a", "m1"), content_hash("a", "m2"))

    def test_normalize_collapses_runs(self):
        self.assertEqual(normalize_text("  x \n y  "), "x y")


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "cache.db"
        self.cache = VectorCache(self.db)
        self.cache.connect()

    def tearDown(self):
        self.cache.close()
        self.tmp.cleanup()

    def test_round_trip(self):
        self.cache.put("hello", (0.5, -0.25), model="mini")
        entry = self.cache.get("hello", model="mini")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.vector, (0.5, -0.25))
        self.assertEqual(entry.dim, 2)

    def test_miss_returns_none(self):
        self.assertIsNone(self.cache.get("absent"))

    def test_hits_increment(self):
        self.cache.put("count me", (1.0,))
        self.cache.get("count me")
        entry = self.cache.get("count me")
        self.assertEqual(entry.hits, 2)

    def test_put_replaces_without_duplicating(self):
        self.cache.put("same", (1.0,))
        self.cache.put("same", (2.0, 3.0))
        self.assertEqual(self.cache.stats()["entries"], 1)
        self.assertEqual(self.cache.get("same").dim, 2)

    def test_prune_by_count(self):
        for index in range(4):
            self.cache.put(f"text {index}", (float(index),), created_at=100.0 + index)
        self.assertEqual(self.cache.prune(max_entries=2), 2)
        self.assertEqual(self.cache.stats()["entries"], 2)

    def test_prune_by_age(self):
        self.cache.put("ancient", (1.0,), created_at=10.0)
        self.cache.put("recent", (2.0,), created_at=4102444800.0)
        self.assertEqual(self.cache.prune(older_than=3600), 1)
        self.assertIsNone(self.cache.get("ancient"))
        self.assertIsNotNone(self.cache.get("recent"))

    def test_empty_vector_is_rejected(self):
        with self.assertRaises(ValueError):
            self.cache.put("no numbers", ())
        self.assertEqual(self.cache.stats()["entries"], 0)

    def test_delete(self):
        self.cache.put("gone", (0.1,))
        self.assertTrue(self.cache.delete("gone"))
        self.assertFalse(self.cache.delete("gone"))


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "cache.db")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_put_then_get(self):
        code, out, _ = self.run_cli("--db", self.db, "put", "cron tick", "--vector", "0.1,0.2")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["stored"])
        code, out, _ = self.run_cli("--db", self.db, "get", "cron tick")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["vector"], [0.1, 0.2])

    def test_miss_exits_one(self):
        code, _, err = self.run_cli("--db", self.db, "get", "never seen")
        self.assertEqual(code, 1)
        self.assertIn("cache miss", err)

    def test_miss_ok_exits_zero(self):
        code, out, _ = self.run_cli("--db", self.db, "get", "never seen", "--miss-ok")
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(out)["hit"])

    def test_prune_needs_a_bound(self):
        code, _, _ = self.run_cli("--db", self.db, "prune")
        self.assertEqual(code, 2)

    def test_parse_vector_rejects_empty(self):
        with self.assertRaises(ValueError):
            parse_vector("  ")


if __name__ == "__main__":
    unittest.main()
