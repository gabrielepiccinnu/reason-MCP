from reason_mcp.link import find_port

WINDOWS = ["Claude to Reason Mixer 2", "Claude to Reason 1"]
MACOS = ["Driver IAC Claude to Reason Mixer", "Driver IAC Claude to Reason", "LogicProMCP-In"]


def test_windows_number_suffix():
    assert find_port(WINDOWS, "Claude to Reason") == "Claude to Reason 1"


def test_macos_localized_iac_prefix():
    assert find_port(MACOS, "Claude to Reason") == "Driver IAC Claude to Reason"
    assert find_port(MACOS, "Claude to Reason Mixer") == "Driver IAC Claude to Reason Mixer"


def test_missing_port():
    assert find_port(["LogicProMCP-In"], "Claude to Reason") is None
