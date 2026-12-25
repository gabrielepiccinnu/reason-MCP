from reason_mcp.server import CATALOG


def test_thor_is_mapped_once_with_current_spelling():
    thor = [s for s in CATALOG["scopes"] if s.lower().startswith("thor")]
    assert thor == ["Thor Polysonic Synthesizer"]
    assert len(CATALOG["scopes"][thor[0]]["items"]) > 100
