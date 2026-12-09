import json

from edmunds_scrape.config import Config, Selection
from edmunds_scrape.scrape import scrape_make

TREE = {"make": ["hyundai"], "model": ["Elantra", "Kona"], "year": ["2026"], "style": ["st-1-se", "st-2-sel"]}


class FakeSession:
    def __init__(self, fail_on: str | None = None):
        self.fail_on = fail_on
        self.visited = []

    def goto(self, sel):
        if self.fail_on and self.fail_on in (sel.model, sel.style) and sel.year is not None:
            raise RuntimeError("blocked")
        return list(TREE[f]) if (f := sel.next_unset()) else []

    def electric(self, sel):
        return sel.model != "Kona"

    def capture(self, sel):
        self.visited.append(sel.style)
        return None

    def recycle(self):
        pass


def test_scrape_make_resumes_after_crash(tmp_path):
    config = Config(start=Selection(), out_dir=tmp_path)
    partial = tmp_path / "hyundai.partial.json"
    start = Selection("hyundai")
    for failing in TREE["model"]:
        partial.unlink(missing_ok=True)
        try:
            scrape_make(FakeSession(fail_on=failing), config, start, partial)
        except RuntimeError:
            pass
        done = json.loads(partial.read_text())["models"] if partial.exists() else []
        assert failing not in done
        session = FakeSession()
        scrape_make(session, config, start, partial)
        assert len(session.visited) == len(TREE["style"]) * len(set(TREE["model"]) - set(done))
        assert sorted(json.loads(partial.read_text())["models"]) == TREE["model"]


def test_ev_only_skips_non_electric_models(tmp_path):
    session = FakeSession()
    scrape_make(session, Config(start=Selection(), out_dir=tmp_path, ev_only=True), Selection("hyundai"),
                tmp_path / "p.json")
    assert len(session.visited) == len(TREE["style"])


def test_scrape_make_resumes_mid_model(tmp_path):
    config = Config(start=Selection(), out_dir=tmp_path)
    partial = tmp_path / "hyundai.partial.json"
    first = FakeSession(fail_on="st-2-sel")
    try:
        scrape_make(first, config, Selection("hyundai"), partial)
    except RuntimeError:
        pass
    done = json.loads(partial.read_text())["styles"] if partial.exists() else []
    session = FakeSession()
    scrape_make(session, config, Selection("hyundai"), partial)
    assert len(done) + len(session.visited) == len(TREE["model"]) * len(TREE["style"])
    assert sorted(json.loads(partial.read_text())["models"]) == TREE["model"]
