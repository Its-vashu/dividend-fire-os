"""Unit tests for shared.theory_report — curated data integrity."""
from shared import theory_report as tr


def test_benner_has_28_markers_sorted_unique():
    years = [m["year"] for m in tr.BENNER_MARKERS]
    assert len(tr.BENNER_MARKERS) == 28
    assert years == sorted(years)
    assert len(set(years)) == 28


def test_every_benner_marker_well_formed():
    valid_rows = {"A", "B", "C", "A/B"}
    for m in tr.BENNER_MARKERS:
        assert {"year", "row", "said", "happened", "verdict"} <= set(m)
        assert m["row"] in valid_rows
        v = m["verdict"].upper()
        assert v.startswith(("HIT", "PARTIAL", "MISS", "UNCERTAIN"))
        assert m["happened"] and m["said"]


def test_benner_tally_matches_audit():
    t = tr.benner_tally()
    assert t == {"hit": 6, "partial": 10, "miss": 11, "uncertain": 1, "total": 28}
    assert t["hit"] + t["partial"] + t["miss"] + t["uncertain"] == t["total"]


def test_theory_card_well_formed():
    valid_buckets = {"weak", "noise", "junk"}
    seen = set()
    for row in tr.THEORY_CARD:
        assert {"theory", "cycle", "testable", "evidence", "india", "verdict", "bucket"} <= set(row)
        assert row["bucket"] in valid_buckets
        assert row["theory"] not in seen, "duplicate theory"
        seen.add(row["theory"])
    assert len(tr.THEORY_CARD) >= 15


def test_theories_grouped_partitions_all():
    g = tr.theories_grouped()
    total = sum(len(v) for v in g.values())
    assert total == len(tr.THEORY_CARD)
    assert g["weak"] and g["noise"] and g["junk"]   # all three buckets populated


def test_bucket_verdict_consistency():
    """A 'junk' theory must never read like a real edge, and a 'weak' one must be flagged real-but-weak."""
    for row in tr.THEORY_CARD:
        v = row["verdict"].upper()
        if row["bucket"] == "weak":
            assert "REAL" in v
        if row["bucket"] == "junk":
            assert any(k in v for k in ("JUNK", "UNFALSIFIABLE", "PSEUDOSCIENCE"))
