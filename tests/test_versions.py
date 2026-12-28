import pytest

from deckkit.evolution import Versions


def test_versions_preserve_order_and_predecessors():
    source = {3: "third", 1: "first", 2: "second"}
    versions = Versions(source)
    source.clear()
    assert list(versions) == [3, 1, 2]
    assert versions.previous(3) is None
    assert versions.previous(1) == "third"
    assert versions.map(lambda k, v: (k, v.upper())).previous(2) == (1, "FIRST")
    with pytest.raises(KeyError):
        versions.previous(0)
    with pytest.raises(TypeError):
        versions[1] = "another"
    with pytest.raises(ValueError, match="at least one"):
        Versions({})
    with pytest.raises(ValueError, match="None"):
        Versions({None: "invalid"})


def test_version_keys_need_not_be_strings():
    from deckkit.views import CodeEvolution

    code = CodeEvolution.from_text({10: "x", 3: "y", 17: "z"})
    assert code.versions.previous(3).text == "x"
    assert code.compare(17, since=10).before.text == "x"
    assert code.at(3).text == "y"
