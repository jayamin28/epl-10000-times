"""The last look at the finished numbers. Each test breaks one real published file and expects a stop."""

import json
import shutil

import pytest

from eplsim import check_output
from eplsim.gates import GateError


@pytest.fixture
def site(tmp_path, root):
    """A copy of what is live, with a helper to change the page and its saved copy together."""
    for f in ("feed.json", "history.json"):
        shutil.copy(root / "site" / f, tmp_path / f)
    shutil.copytree(root / "site" / "snapshots", tmp_path / "snapshots")
    return tmp_path


def _edit(site, change, both=True):
    feed = json.loads((site / "feed.json").read_text(encoding="utf-8"))
    change(feed)
    text = json.dumps(feed)
    (site / "feed.json").write_text(text, encoding="utf-8")
    if both:
        (site / "snapshots" / f"mw{feed['meta']['matchweek']:02d}.json").write_text(text, encoding="utf-8")
    return feed


def _status(results):
    return {r["gate"]: r["status"] for r in results}


def test_what_is_live_now_passes(site):
    got = _status(check_output.check_site(site))
    assert len(got) == 5
    assert all(s == "pass" for g, s in got.items() if g != "output_big_moves") and got["output_big_moves"] in ("pass", "warn")


def test_every_saved_gameweek_adds_up_and_is_possible(root):
    weeks = sorted((root / "site" / "snapshots").glob("mw*.json"))
    assert len(weeks) >= 18
    for p in weeks:
        feed = json.loads(p.read_text(encoding="utf-8"))
        for check in (check_output.is_complete, check_output.adds_up, check_output.is_possible):
            assert check(feed)["status"] == "pass", (p.name, check(feed))


def test_title_chances_over_100_percent_stop_the_run(site):
    _edit(site, lambda f: f["clubs"][0].update(title=f["clubs"][0]["title"] + 0.05))
    with pytest.raises(GateError, match="output_adds_up: title adds to 1.05"):
        check_output.check_site(site)


def test_a_club_that_finishes_twice_stops_the_run(site):
    _edit(site, lambda f: f["matrix"]["probs"][3].__setitem__(0, f["matrix"]["probs"][3][0] + 0.1))
    with pytest.raises(GateError, match="output_adds_up"):
        check_output.check_site(site)


@pytest.mark.parametrize("change", [lambda c: c.update(exp_pts=c["pts_now"] - 1.0), lambda c: c.update(pts_p90=115),
                                    lambda c: c.update(pts_p10=c["pts_p90"] + 1)])
def test_impossible_points_stop_the_run(site, change):
    _edit(site, lambda f: change(f["clubs"][5]))
    with pytest.raises(GateError, match="output_is_possible"):
        check_output.check_site(site)


@pytest.mark.parametrize("change", [lambda f: f["clubs"].pop(), lambda f: f["meta"].update(n_sims=1000),
                                    lambda f: f["clubs"][0].update(played=f["clubs"][0]["played"] - 1)])
def test_missing_pieces_stop_the_run(site, change):
    _edit(site, change)
    with pytest.raises(GateError, match="output_is_complete"):
        check_output.check_site(site)


def test_a_page_that_differs_from_the_saved_copy_stops_the_run(site):
    _edit(site, lambda f: f["meta"].update(generated_at="2020-01-01T00:00:00Z"), both=False)
    with pytest.raises(GateError, match="saved copy of Gameweek .* is different"):
        check_output.check_site(site)


def test_no_saved_copy_stops_the_run(site):
    week = json.loads((site / "feed.json").read_text(encoding="utf-8"))["meta"]["matchweek"]
    (site / "snapshots" / f"mw{week:02d}.json").unlink()
    with pytest.raises(GateError, match="is missing"):
        check_output.check_site(site)


def test_a_history_chart_that_disagrees_stops_the_run(site):
    h = json.loads((site / "history.json").read_text(encoding="utf-8"))
    h["clubs"]["Liverpool"]["top4"][-1] = 0.0001
    (site / "history.json").write_text(json.dumps(h), encoding="utf-8")
    with pytest.raises(GateError, match="Liverpool top4 differs"):
        check_output.check_site(site)


def test_a_big_move_warns_but_does_not_stop(site):
    feed = json.loads((site / "feed.json").read_text(encoding="utf-8"))
    before = json.loads(json.dumps(feed))
    a, b = before["clubs"][0], before["clubs"][1]
    a["title"], b["title"] = a["title"] + 0.3, b["title"] - 0.3
    got = check_output.big_moves(feed, before)
    assert got["status"] == "warn" and not got["blocking"] and "title 30 points" in got["detail"]
    assert check_output.big_moves(feed, None)["status"] == "skipped"


def test_the_command_fails_loudly_and_passes_quietly(site, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert check_output.main([str(site)]) == 0
    assert "output_adds_up: pass" in capsys.readouterr().out
    _edit(site, lambda f: f["clubs"][0].update(relegated=0.9))
    assert check_output.main([str(site)]) == 1
    assert capsys.readouterr().out.startswith("::error::Not publishing. ")


def test_the_workflow_checks_the_numbers_before_it_saves_or_deploys(root):
    yml = (root / ".github" / "workflows" / "weekly.yml").read_text(encoding="utf-8")
    order = [yml.index(s) for s in ("python -m eplsim.run_week", "python -m eplsim.check_output", "git commit -m",
                                    "upload-pages-artifact", "deploy-pages", "Check the live page has this run's data")]
    assert order == sorted(order)
