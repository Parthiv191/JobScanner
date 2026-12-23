from dataclasses import replace
from pathlib import Path

import pytest

from jobscanner.__main__ import is_urgent
from jobscanner.config import ListSpec, load_config
from jobscanner.emailer import render
from jobscanner.filters import Track, evaluate, rank, track_of

from .test_filters import CRIT, posting

ROOT = Path(__file__).parent.parent
CFG = load_config(ROOT / "config.yaml")
TRACKS = CFG.criteria.tracks


def name_of(title):
    i = track_of(title, TRACKS)
    return None if i is None else TRACKS[i].name


@pytest.mark.parametrize("title,track", [
    ("ASIC Design Engineer Intern", "Chip design & verification"),
    ("Analog/Mixed-Signal IC Design Intern", "Chip design & verification"),
    ("Digital RTL Design Engineer Intern", "Chip design & verification"),
    ("Design Verification Intern, BS - Summer 2027", "Chip design & verification"),
    ("Intern - HBM Design Architecture", "Chip design & verification"),
    ("Post-Silicon Validation Intern", "Silicon test & validation"),
    ("Applications Engineer Intern", "Hardware & electronics"),
    ("FPGA Engineer Intern", "FPGA & digital hardware"),
    ("Embedded Software Engineer Intern", "Embedded & firmware"),
    ("Power Electronics Intern", "Power electronics & batteries"),
    ("Electrical Engineering Intern (Summer 2027)", "Hardware & electronics"),
    ("RF Engineering Intern", "Hardware & electronics"),
    ("Substation Electrical Engineering Intern", "Hardware & electronics"),  # utility roles are kept, ranked last
    ("Power Distribution Engineering Intern", "Hardware & electronics"),
    ("Electrical Engineering Intern - Construction", "Hardware & electronics"),
    ("Controls Engineer Intern", "Hardware & electronics"),
    ("Software Engineer Intern", None),
    ("Public Policy Intern", None),                       # "ic" inside a word
    ("Performance Engineering Intern", None),             # "rf" inside a word
    ("Industrial Engineering Intern - Portland, OR", None),  # "rtl" inside Portland
    ("Graduate Marketing Intern", None),                  # "ate" inside a word
    ("Traffic Design Intern", None),                      # "ic design" inside a word
])
def test_title_maps_to_first_matching_track(title, track):
    assert name_of(title) == track


@pytest.mark.parametrize("title", [
    "Civil Engineering Intern - Electrical",
    "Electrical Technician Intern (Associate's Degree Only)",
    "Validation Engineering Co-op",
    "Mechanical Engineer Intern - Electronics Cooling",
    "Software Validation Intern",
    "MBA Electronics Intern",
])
def test_excluded_titles_are_dropped_even_with_a_track(title):
    spec = CFG.lists[0]
    assert not spec.wants(title)


def test_chip_titles_survive_the_utility_excludes():
    spec = CFG.lists[0]
    assert spec.wants("ASIC Design Intern")
    assert spec.wants("Analog IC Design Intern - Power Management")


def test_wants_rejects_a_trackless_title():
    s = ListSpec("eng", tracks=[Track("Chips", ["asic"])])
    assert s.wants("ASIC Intern") and not s.wants("Marketing Intern")


def test_lists_share_tracks_and_excludes():
    assert all(l.tracks == TRACKS for l in CFG.lists)
    assert not CFG.lists[0].wants("Software Engineer Intern")


def test_excluded_company_is_dropped():
    crit = replace(CRIT, tracks=TRACKS, exclude_companies=["AECOM", "Burns & McDonnell"])
    title = "Electrical Engineering Intern"
    assert evaluate(posting(company="Burns & McDonnell", title=title), crit) is None
    assert evaluate(posting(company="NVIDIA", title=title), crit) is not None
    assert evaluate(posting(company="AECOM Corporation", title=title), crit) is None


def test_trackless_posting_is_not_a_match():
    crit = replace(CRIT, tracks=TRACKS)
    assert evaluate(posting(company="NVIDIA", title="Marketing Intern"), crit) is None


def test_match_records_track_and_tier():
    crit = replace(CRIT, tracks=TRACKS)
    m = evaluate(posting(company="NVIDIA", title="FPGA Engineer Intern"), crit)
    assert (m.track, m.tier) == ("FPGA & digital hardware", 2)


def test_rank_puts_tier_before_priority_company():
    crit = replace(CRIT, tracks=TRACKS)
    hardware_at_top = evaluate(posting(row_id="a", company="NVIDIA", title="Electrical Engineering Intern"), crit)
    chip_elsewhere = evaluate(posting(row_id="b", company="Acme", title="ASIC Design Intern", salary="$40 /hr"), crit)
    assert hardware_at_top.priority and not chip_elsewhere.priority
    assert rank([hardware_at_top, chip_elsewhere]) == [chip_elsewhere, hardware_at_top]


def test_is_urgent_follows_the_track():
    crit = replace(CRIT, min_hourly_pay=None, locations=["TX"], tracks=TRACKS)  # no pay bar, no top company
    cfg = type("Cfg", (), {"criteria": crit})()
    chip = evaluate(posting(company="Acme", title="ASIC Design Intern"), crit)
    firmware = evaluate(posting(company="Acme", title="Firmware Intern"), crit)
    assert chip is not None and firmware is not None
    assert is_urgent(chip, cfg) and not is_urgent(firmware, cfg)


def test_email_shows_track_label():
    crit = replace(CRIT, tracks=TRACKS)
    m = evaluate(posting(company="NVIDIA", title="ASIC Design Intern"), crit)
    _, text, html = render([m])
    assert "Chip design &amp; verification" in html
    assert "Chip design & verification" in text


LOCAL_CRIT = replace(CRIT, min_hourly_pay=None, locations=["TX", "CT", "MA", "NC"], local=["CT", "MA", "NC"], tracks=TRACKS)
PLACES = LOCAL_CRIT.local


def _local_email(*specs, digest=False):
    ms = [evaluate(posting(row_id=str(i), company=co, title="ASIC Design Intern", location=loc), LOCAL_CRIT)
          for i, (co, loc) in enumerate(specs)]
    return ms, render(ms, local=PLACES, digest=digest)


def test_local_postings_are_marked_and_lead_the_email():
    ms, (subject, text, html) = _local_email(
        ("Texas Co", "Austin, TX, United States"), ("Nutmeg Labs", "Hartford, CT, United States"),
        ("Tarheel Chips", "Raleigh, NC, United States"))
    assert [m.local for m in ms] == [False, True, True]
    for body in (text, html):
        assert "Local · CT · MA · NC" in body and "Everywhere else" in body
        low = body.lower()
        local_at, rest_at = body.index("Local · CT"), body.index("Everywhere else")
        assert local_at < rest_at
        assert local_at < low.index("nutmeg labs", local_at) < low.index("tarheel chips", local_at) < rest_at
        assert rest_at < low.index("texas co", rest_at)
    assert "(2 local)" in subject


def test_digest_subject_keeps_the_local_count():
    _, (subject, _, _) = _local_email(("Nutmeg Labs", "Hartford, CT, United States"), digest=True)
    assert subject.startswith("☀️ Daily digest: 1 more internship (1 local)")


def test_no_heading_without_local_matches():
    _, (subject, text, html) = _local_email(("Texas Co", "Austin, TX, United States"))
    assert "local" not in subject.lower()
    for body in (text, html):
        assert "Local" not in body and "Everywhere else" not in body


def test_all_local_has_no_everywhere_else():
    _, (_, text, html) = _local_email(("Nutmeg Labs", "Boston, MA, United States"))
    assert "Local · CT · MA · NC" in text and "Everywhere else" not in text + html


def test_local_is_urgent_even_without_a_top_track_or_pay():
    crit = replace(LOCAL_CRIT, tracks=[Track("Firmware", ["firmware"])])  # not an urgent track
    cfg = type("Cfg", (), {"criteria": crit})()
    near = evaluate(posting(company="Acme", title="Firmware Intern", location="Hartford, CT"), crit)
    far = evaluate(posting(company="Acme", title="Firmware Intern", location="Austin, TX"), crit)
    assert is_urgent(near, cfg) and not is_urgent(far, cfg)


def test_local_does_not_let_trackless_or_excluded_titles_through():
    where = "Hartford, CT, United States"
    assert evaluate(posting(title="Marketing Intern", location=where), LOCAL_CRIT) is None
    assert not CFG.lists[0].wants("Civil Engineering Intern - Electrical")  # title excludes run before evaluate
    assert evaluate(posting(company="AECOM", title="Electrical Engineering Intern", location=where),
                    replace(LOCAL_CRIT, exclude_companies=["AECOM"])) is None


def test_default_config_lists_ct_ma_nc_as_local():
    assert CFG.criteria.local == ["CT", "MA", "NC"]
