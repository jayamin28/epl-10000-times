import json
from pathlib import Path

import pytest

from eplsim import post_facts as pf

FEED = Path(__file__).resolve().parents[1] / "site" / "feed.json"


def test_odds_are_phrased_the_way_posts_print_them():
    assert pf.pct(0.6631) == "66%"
    assert pf.pct(0.0785) == "7.8%"
    assert pf.pct(0.0002) == "under 0.1%"
    assert pf.pct(0.0) == "0%"
    assert pf.one_in(0.0539) == "1 in 19"
    assert pf.one_in(0.0002) == "1 in 5,000"
    assert pf.seasons(0.6631) == "6,631 of 10,000"
    assert pf.odds(0.6631) == "66%, 6,631 of 10,000, misses 1 in 3"
    assert pf.odds(0.0539) == "5.4%, 539 of 10,000, 1 in 19"
    assert [pf.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22)] == ["1st", "2nd", "3rd", "4th", "11th", "12th",
                                                                         "13th", "21st", "22nd"]


def test_check_passes_numbers_on_the_sheet_and_flags_the_rest():
    sheet = "Arsenal 66%, misses 1 in 3. Liverpool 1 in 19. Man United 18th, 7.8%. Hull 40%. 11 different champions."
    assert pf.check("After Gameweek 10", sheet) == ["10"]  # 10 is not on this sheet
    assert pf.check("Arsenal win it in 66% of seasons, Liverpool 1 in 19, from 1 to 10,000.", sheet) == []
    assert pf.check("Arsenal win it in 71% and Liverpool 1 in 22.", sheet) == ["71%", "1 in 22"]
    # a "1 in N" must be on the sheet as a phrase; a bare 13 elsewhere does not make "1 in 13" true
    assert pf.check("United are 18th but go down 1 in 13.", sheet + " about 13 seasons") == ["1 in 13"]
    assert pf.check("United go down 1 in 13.", sheet + " misses 1 in 13") == []


@pytest.mark.skipif(not FEED.exists(), reason="needs a committed feed")
def test_fact_sheet_from_the_committed_feed_holds_every_headline_number():
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    sheet = pf.fact_sheet(feed)
    gw = feed["meta"]["matchweek"]
    assert f"# Fact sheet: after Gameweek {gw}" in sheet
    top = feed["clubs"][0]
    assert f"| {top['team']} |" in sheet and pf.pct(top["title"]) in sheet
    assert "Analysis for fun. Not betting advice." in sheet
    assert "—" not in sheet
    # a draft built only from the sheet passes its own check
    assert pf.check(sheet, sheet) == []


def test_changes_are_phrased_for_change_indicators():
    assert pf.change(0.5073, 0.3786) == "down 13 points"
    assert pf.change(0.0926, 0.0868) == "down 0.6 points"
    assert pf.change(0.2467, 0.3558) == "up 11 points"
    assert pf.change(0.40, 0.4002) == "no change"
    assert pf.change(0.020, 0.008) == "down 1.2 points"
    assert pf.change(0.8020, 0.7760) == "down 2.6 points"   # inside the noise: never rounded up to 3
    assert pf.was(0.5073, 0.3786) == "38% (was 51%, down 13 points)"
    assert pf.was(0.0926, 0.0868) == "8.7% (was 9.3%, down 0.6 points, within noise)"
    assert pf.within_noise(0.40, 0.4299) and not pf.within_noise(0.40, 0.43) and not pf.within_noise(0.40, 0.4002)


@pytest.mark.skipif(not FEED.exists(), reason="needs a committed feed")
def test_change_section_agrees_with_the_movers():
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    prev = pf.previous(feed, FEED)
    if prev is None:
        pytest.skip("no earlier snapshot")
    sheet = pf.fact_sheet(feed, prev)
    assert f"## Change since Gameweek {feed['movers']['since_matchweek']}" in sheet
    # every mover's before and after is the same number in the change table
    for r in feed["movers"]["rows"]:
        if r["race"] in ("title", "top4", "relegated"):
            assert pf.was(r["before"], r["after"]) in sheet, r
    assert pf.check(sheet, sheet) == []


def test_since_measures_changes_from_an_earlier_gameweek():
    feed = json.loads(FEED.read_text())
    mw = int(feed["meta"]["matchweek"])
    if mw < 3 or not (FEED.parent / "snapshots" / f"mw{mw - 2}.json").exists():
        pytest.skip("needs two earlier snapshots")
    prev = pf.previous(feed, FEED, mw - 2)
    assert int(prev["meta"]["matchweek"]) == mw - 2
    assert f"## Change since Gameweek {mw - 2}" in pf.fact_sheet(feed, prev)
