"""The README demo table must match what the rules engine decides now."""

import seed_sync


def test_readme_table_matches_the_engine():
    text = seed_sync.README.read_text(encoding="utf-8")
    expected = seed_sync.block(seed_sync.rows())
    assert seed_sync.current_block(text) == expected, "Run: cd agent && uv run python seed_sync.py"


def test_seed_outcomes_match_agents_md():
    table = {row["seed"]: row for row in seed_sync.rows()}
    assert table[1]["amount"] == "€14.75"
    assert table[2]["amount"] == "€44.95"
    assert table[3]["amount"] == "nothing"
    assert "AT-REGIONAL" in table[4]["outcome"]
    assert "FORCE-MAJEURE" in table[5]["outcome"]
    assert table[6]["amount"] == "€1.50"
    assert "ready" in table[7]["outcome"]
