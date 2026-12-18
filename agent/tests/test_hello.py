from hello import connection_status


def test_connection_status_is_ok():
    status = connection_status()
    assert status["ok"] is True
    assert "Project X" in status["summary"]
