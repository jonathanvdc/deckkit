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


def fragments(document, ranges):
    return [document.text[r.start : r.end] for r in ranges]


def test_edit_ranges_resolve_in_the_correct_source_including_changed_indentation():
    before = document(("call", "render(file1, old)"))
    after = document(("new", "start()"), ("call", "    render(file2, new)"))
    comparison = CodeComparison(before, after)
    assert fragments(before, comparison.ranges("edited", side="before")) == [
        "file1",
        "old",
    ]
    assert fragments(after, comparison.ranges("edited")) == ["file2", "new"]
    assert fragments(after, comparison.ranges("edited", unit="grapheme")) == [
        "2",
        "new",
    ]
    assert fragments(after, comparison.ranges("reindented")) == ["    "]
    assert fragments(after, comparison.ranges()) == ["start()", "    ", "file2", "new"]


def test_token_edits_follow_lexical_boundaries_and_graphemes():
    from deckkit.views import CodeSpan

    def literal(value):
        return CodeDocument(
            (CodeLine("print(", CodeSpan(value, token="string"), ")", key="call"),)
        )

    before, after = literal("a b"), literal("a e\u0301")
    result = CodeComparison(before, after)
    assert fragments(after, result.ranges("edited")) == ["a e\u0301"]
    (cluster,) = result.ranges("edited", unit="grapheme")
    assert fragments(after, [cluster]) == ["e\u0301"]
    assert after.source.resolve(cluster).ranges == (cluster,)


def test_pure_deletions_have_no_synthetic_after_range():
    before = document(("a", "return x + y"))
    after = document(("a", "return x"))
    change = CodeComparison(before, after)
    assert not change.ranges()
    assert fragments(before, change.ranges(side="before")) == [" + y"]


def test_code_evolution_exposes_the_comparison_behind_default_marks():
    from deckkit.views import CodeEvolution

    versions = CodeEvolution.from_text(
        {"first": "run(10)", "second": "run(100)", "third": "start()\nrun(100)"}
    )
    assert versions.compare("first").before.text == ""
    assert not versions.at("first").lines[0].marks
    diff = versions.compare("second")
    assert diff.changes[0].kinds == {"edited"}
    assert versions.at("second").lines[0].marks[0].role == "edited"
    assert not versions.compare("third").lines("edited")
    assert versions.compare("third", since="first").lines("edited")


def test_generated_matching_keys_never_collide_with_later_explicit_keys():
    from deckkit.views import CodeEvolution

    evolution = CodeEvolution(
        {
            "before": (CodeLine("start()"),),
            "after": (CodeLine("start()"), CodeLine("new()", key="auto:0:0")),
        },
    )
    old = evolution.at("before").lines[0]
    first, second = evolution.at("after").lines
    assert first.key == old.key and second.key != first.key


def test_decorated_space_is_part_of_the_body_for_every_edit_unit():
    before = document(("k", "x"))
    after = document(("k", "  \u0301x"))
    assert after.lines[0].indent == " "
    assert after.lines[0].body == " \u0301x"
    for unit in ("token", "grapheme"):
        ranges = CodeComparison(before, after).ranges(unit=unit)
        assert fragments(after, ranges) == [" ", " \u0301"]
        for span in ranges:
            assert after.source.resolve(span).ranges == (span,)


def test_evolution_retains_keyed_blank_lines_and_infers_one_language():
    from deckkit.views import CodeEvolution

    versions = CodeEvolution(
        {
            "initial": (CodeLine("", key="placeholder"),),
            "next": CodeDocument((CodeLine("x", key="placeholder"),), "custom"),
        },
    )
    first = versions.compare("initial")
    assert first.before.language == first.after.language == "custom"
    assert first.changes[0].after.line.key == "placeholder"
    assert versions.compare("next").changes[0].kinds == {"edited"}
    assert versions.at("initial", focus=1).lines[0].key == "placeholder"


def test_grapheme_crossing_spans_keeps_both_classified_tokens_intact():
    from deckkit.views import CodeSpan

    def doc(word):
        return CodeDocument(
            (
                CodeLine(
                    CodeSpan("za", "left"), CodeSpan("\u0301" + word, "right"), key="k"
                ),
            )
        )

    before, after = doc("foo"), doc("bar")
    result = CodeComparison(before, after)
    assert fragments(after, result.ranges()) == [after.text]
    assert fragments(after, result.ranges(unit="grapheme")) == ["bar"]


def test_token_edits_preserve_adjacent_pygments_operators_and_punctuation():
    def doc(text):
        return CodeDocument.from_text(text, language="python")

    old, new = doc("a=-1"), doc("a=1")
    comparison = CodeComparison(old, new)
    assert fragments(old, comparison.ranges("edited", side="before")) == ["-"]
    assert fragments(new, comparison.ranges("edited")) == []
    old, new = doc("if (x):"), doc("if (x,):")
    assert fragments(new, CodeComparison(old, new).ranges("edited")) == [","]
