from deckkit.views import CodeComparison, CodeDocument, CodeLine


def document(*lines):
    return CodeDocument(tuple(CodeLine(body, key=key) for key, body in lines))


def test_reordered_edits_have_independent_movement_and_content_changes():
    old = document(
        ("a", "run(1)"), ("b", "check()"), ("c", "finish()"), ("d", "obsolete()")
    )
    new = document(
        ("x", "start()"), ("b", "    check()"), ("c", "finish()"), ("a", "    run(2)")
    )
    result = CodeComparison(old, new)
    assert [c.kinds for c in result.changes] == [
        {"added"},
        {"reindented"},
        {"edited", "moved", "reindented"},
        {"removed"},
    ]
    move = result.changes[2]
    assert move.before.number == 1 and move.after.number == 4
    assert move.before.line.key == move.after.line.key == "a"
    assert result.alignment[2].kinds == set()


def test_insertions_do_not_turn_unchanged_lines_into_moves():
    before = CodeDocument.from_text("read()\nprint()")
    after = CodeDocument.from_text("start()\nread()\nprint()")
    (added,) = CodeComparison(before, after).changes
    assert added.before is None and added.after.number == 1
    assert not CodeComparison(after, after).changes


def test_empty_sources_have_no_implicit_added_or_removed_row():
    empty = CodeDocument.from_text("")
    assert not CodeComparison(empty, empty).alignment
    (removed,) = CodeComparison(CodeDocument.from_text("x"), empty).changes
    assert removed.before.number == 1 and removed.after is None


def test_line_selections_group_adjacent_changes_and_skip_absent_sides():
    before = CodeDocument.from_text("old\nfirst()\nlast()")
    after = CodeDocument.from_text("first()\nx\ny\nlast()\nz")
    comparison = CodeComparison(before, after)
    assert [after.source.resolve(s).lines for s in comparison.lines("added")] == [
        (2, 3),
        (5, 5),
    ]
    assert not comparison.lines("removed")
    (removed,) = comparison.lines("removed", side="before")
    assert before.source.resolve(removed).lines == (1, 1)
