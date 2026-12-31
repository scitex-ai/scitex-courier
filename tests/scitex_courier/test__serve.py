"""What the two web servers give out, and to whom."""

import http.client
import json
import threading

import pytest

import scitex_courier as courier


@pytest.fixture
def visit():
    """Start a server and send it one request; the answer is (status, headers, content)."""
    servers = {}

    def _visit(server, path, *, method="GET", body=None, headers=None):
        if id(server) not in servers:
            servers[id(server)] = server
            threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        line = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            line.request(method, path, body, headers or {})
            answer = line.getresponse()
            return answer.status, answer.headers, answer.read()
        finally:
            line.close()

    yield _visit
    for server in servers.values():
        server.shutdown()
        server.server_close()


@pytest.fixture
def desk(world):
    desk = courier.Desk(world.folder / "desk", world.folder / "sender")
    desk.hold(world.sealed, {name: world.public[name] for name in ("a", "b")})
    return desk


@pytest.fixture
def pieces(world, desk):
    return courier.PieceServer("127.0.0.1", 0, relay=world.relay, side=world.side, desk=desk)


@pytest.fixture
def status(desk):
    return courier.StatusServer(0, desk=desk)


# ---- for the other machines ----
@pytest.mark.parametrize(
    "path", ["/", "/pieces", "/pieces/", "/side/", "/status", "/log", "/pieces/../a", "/pieces/%2e%2e/a"]
)
def test_nothing_is_listed_and_no_other_file_is_given(visit, pieces, path):
    # Arrange
    server = pieces
    # Act
    code, _, content = visit(server, path)
    # Assert
    assert (code, json.loads(content)) == (404, {"error": "not found"})


def test_a_relay_that_has_no_desk_answers_no_request(world, visit):
    # Arrange
    server = courier.PieceServer("127.0.0.1", 0, relay=world.relay)
    request = json.dumps(courier.request_key(world.sealed.file_id, "a", world.folder / "a"))
    # Act
    code, _, _ = visit(server, "/key", method="POST", body=request)
    # Assert
    assert code == 404


@pytest.mark.parametrize("body", [b"", b"{", b"[]", b"null", b"[" * 60000, b'{"file": 1, "device": 2}'])
def test_a_broken_request_is_answered_and_the_server_goes_on(world, visit, pieces, body):
    # Arrange
    name = world.sealed.wanted()[0]
    # Act
    code, _, _ = visit(pieces, "/key", method="POST", body=body)
    # Assert
    assert (code in (400, 403), visit(pieces, f"/pieces/{name}")[0]) == (True, 200)


@pytest.mark.parametrize("length", ["-1", "x", str(10**9), ""])
def test_a_request_of_a_senseless_length_is_not_read(visit, pieces, length):
    # Arrange
    headers = {"Content-Length": length}
    # Act
    code, _, _ = visit(pieces, "/key", method="POST", headers=headers)
    # Assert
    assert code == 404


# ---- for this machine ----
def test_the_status_shows_every_device(world, visit, status, desk):
    # Arrange
    desk.cancel(world.sealed.file_id, "b")
    # Act
    _, _, content = visit(status, "/status")
    # Assert
    assert json.loads(content) == {
        "incoming": {},
        "outgoing": {world.sealed.file_id: {"a": "waiting", "b": "cancelled"}},
    }


def test_the_log_can_be_read(visit, status):
    # Arrange
    server = status
    # Act
    _, _, content = visit(server, "/log")
    # Assert
    assert [event["event"] for event in json.loads(content)] == ["held"]


def test_the_page_may_load_nothing_from_elsewhere(visit, status):
    # Arrange
    server = status
    # Act
    code, headers, content = visit(server, "/")
    # Assert
    assert (code, headers["Content-Security-Policy"][:18], b"//" in content.split(b"<script>")[0]) == (
        200,
        "default-src 'none'",
        False,
    )


def test_a_foreign_web_page_cannot_read_the_status_under_its_own_name(visit, status):
    # Arrange
    headers = {"Host": f"evil.example:{status.server_port}"}
    # Act
    code, _, content = visit(status, "/status", headers=headers)
    # Assert
    assert (code, b"outgoing" in content) == (403, False)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "localhost:80"])
def test_this_machine_may_read_the_status(visit, status, host):
    # Arrange
    headers = {"Host": host}
    # Act
    code, _, _ = visit(status, "/status", headers=headers)
    # Assert
    assert code == 200


def test_the_status_listens_on_this_machine_only(status):
    # Arrange
    server = status
    # Act
    host = server.server_address[0]
    server.server_close()
    # Assert
    assert host == "127.0.0.1"


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_the_status_changes_nothing(visit, status, method):
    # Arrange
    server = status
    # Act
    code, _, _ = visit(server, "/status", method=method)
    # Assert
    assert code in (404, 501)
