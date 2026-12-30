import tempfile, shutil, time, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
from datetime import date, timedelta
import app, engine


class RecallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name).resolve()
        cls.files = cls.base / "files"
        shutil.copytree(engine.BASE / "Examples", cls.files)
        for module in (engine, app):
            p = patch.object(module, "HOME", cls.base / "index")
            p.start()
            cls.addClassCleanup(p.stop)
        cls.lib = engine.Library()
        cls.addClassCleanup(cls.lib.db.close)
        cls.lib.scan(cls.files)
        cls.wait()

    @classmethod
    def wait(cls):
        timeout = time.monotonic() + 90
        while cls.lib.state["busy"]:
            if time.monotonic() > timeout:
                raise TimeoutError()
            time.sleep(0.05)
        if cls.lib.state["errors"]:
            raise RuntimeError(cls.lib.state)

    def ask(self, q):
        return self.lib.search(q)["files"][0]

    def test_semantic(self):
        self.assertEqual(self.ask("vacation itinerary")["name"], "Kyoto.md")
        self.assertEqual(self.ask("computer vision")["name"], "Neural networks.pdf")

    def test_ocr(self):
        f = self.ask("screenshot of portfolio")
        self.assertIn("portfolio", self.lib.get(f["id"])["body"].lower())

    def test_summary(self):
        f = self.ask("neural networks pdf")
        self.assertIn("gradient", app.api(self.lib, "info", f)["summary"])

    def test_duplicate(self):
        self.assertEqual(self.lib.search(page="Duplicates")["count"], 2)

    def test_organize(self):
        with self.assertRaises(ValueError):
            app.organize(self.lib, str(self.files))
        r = app.organize(self.lib, str(self.base))
        self.assertEqual(r["copied"], 5)

        def contents(d):
            return {x.read_bytes() for x in d.rglob("*") if x.is_file()}

        self.assertEqual(contents(Path(r["target"])), contents(self.files))
        self.assertEqual(contents(self.files), contents(engine.BASE / "Examples"))

    def test_pin(self):
        f = self.ask("kyoto")
        for n in [1, 0]:
            app.api(self.lib, "pin", f)
            self.assertEqual(self.lib.search(page="Pinned")["count"], n)

    def test_activity(self):
        f = self.ask("neural networks pdf")
        tuesday = date.today() - timedelta(days=(date.today().weekday() - 1) % 7 or 7)
        with self.lib.db:
            self.lib.db.execute(
                "insert into events values(?,?)",
                (f["id"], time.mktime(tuesday.timetuple())),
            )
            self.lib.db.execute(
                "insert into events values(?,?)", (f["id"], time.time())
            )
        self.assertEqual(
            self.ask("Find that PDF about neural networks I opened last Tuesday")["id"],
            f["id"],
        )
        self.assertEqual(app.api(self.lib, "timeline", {})[0]["action"], "Opened")

    def test_office(self):
        p = self.base / "test.docx"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", "<doc><t>research</t></doc>")
        self.assertEqual(engine.extract(p, "Office")[0], "research")

    def test_update_remove(self):
        d = self.base / "other"
        d.mkdir()
        p = d / "item.txt"
        p.write_text("before")
        self.lib.scan(d)
        self.wait()
        f = self.ask("item")
        p.write_text("after edit")
        self.lib.scan()
        self.wait()
        self.assertEqual(self.lib.get(f["id"])["body"], "after edit")
        p.unlink()
        self.lib.scan()
        self.wait()
        with self.assertRaises(ValueError):
            self.lib.get(f["id"])
        self.lib.forget(str(d))
        self.assertNotIn(str(d), self.lib.roots())


if __name__ == "__main__":
    unittest.main()
