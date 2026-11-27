import pytest

from superdev_agy.clarify import Clarifier


def test_bilingual_vague_word_and_short_detection(tmp_path):
    c = Clarifier()
    assert c.needs_clarification("short")
    assert c.needs_clarification("我们大概下周支持多人联机功能")
    assert c.needs_clarification("We should maybe support offline cache in this release")
    assert not c.needs_clarification("Implement deterministic SHA-256 hash chain verification for events.jsonl.")

    q = c.next_question("我们大概下周支持多人联机功能")
    assert "大概" in q.text
    merged = c.record_answer("我们大概下周支持多人联机功能", q, "精确支持4人")
    assert "精确支持4人" in merged

    q_en = c.next_question("Support maybe exporting PDF")
    merged_en = c.record_answer("Support maybe exporting PDF", q_en, "must support")
    assert "must support" in merged_en

    out = tmp_path / "clarify.md"
    written = c.append_records(out)
    assert "Requirement clarification log" in written
    assert out.is_file()

    with pytest.raises(ValueError):
        c.next_question("A completely concrete requirement longer than ten characters.")
