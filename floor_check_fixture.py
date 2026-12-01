import argparse
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass

from cast.fixtures import initialize_demo
from rehearsal.http import make_server, request_json
from storage import connect
from tests import BASE_POINTS, LocalService


@dataclass(frozen=True)
class FloorCheckPair:
    room: LocalService
    desk: LocalService
    lead: dict


def call(peer, method, path, expected=200, **fields):
    options = {"body": fields} if method == "POST" else {"query": fields}
    status, result = request_json(peer.base, method, path, **options)
    if status != expected:
        raise RuntimeError(f"{method} {path}: expected {expected}, got {status}: {result}")
    return result


def prepare(peer):
    sample = call(peer, "POST", "/sample")
    issue = call(peer, "POST", "/issues", session_id="day",
                 calibration_id=sample["calibration_id"], positions=BASE_POINTS)
    return call(peer, "POST", "/leads", session_id="day", room_id="east",
                issue_id=issue["issue_id"], performer_id="lin")


@contextmanager
def prepared_pair():
    with ExitStack() as stack:
        peers = []
        for _ in range(2):
            peer = LocalService()
            stack.callback(peer.close)
            peer.start()
            peers.append(peer)
        room, desk = peers
        lead = prepare(room)
        if prepare(desk) != lead:
            raise RuntimeError("The two instances lack the same frozen lead")
        yield FloorCheckPair(room, desk, lead)


def room_requests(check_id):
    def action(request_id, kind, **fields):
        return {"check_id": check_id, "request_id": request_id, "kind": kind, **fields}

    return (
        action("A", "step", delta=[1, 0]),
        action("look", "open_read"),
        action("reading", "submit_read", read_id="look", point=[1, 1]),
        action("B", "step", delta=[1, 0]),
        action("end", "close"),
    )


def baseline():
    with prepared_pair() as pair:
        step = {"session_id": "day", "lead_id": pair.lead["lead_id"],
                "performer_id": "lin", "delta": [1, 0]}
        for peer, order in ((pair.room, ("A", "B")), (pair.desk, ("B", "A"))):
            for name in order:
                call(peer, "POST", "/corrections", request_id=name, **step)
        order = [row["request_id"] for row in
                 call(pair.room, "GET", "/positions", session_id="day")["corrections"]]
        request = {"session_id": "day", "request_id": "ordinary"}
        signed = call(pair.desk, "POST", "/signoffs", **request)
        review = signed["sheet"]["review"]
        actual = {"room_order": order,
                  "desk_order": [row["request_id"] for row in review["corrections"]],
                  "ordinary_signed_point": review["positions"]["lin"]}
        expected = {"room_order": ["A", "B"], "desk_order": ["B", "A"],
                    "ordinary_signed_point": [3, 0]}
        if actual != expected:
            raise RuntimeError(f"V1 comparison changed: {actual}")
        pair.desk.restart()
        archived = call(pair.desk, "GET", "/signoffs", sheet_no=signed["sheet"]["sheet_no"])
        if archived != signed or call(pair.desk, "POST", "/signoffs", **request) != signed:
            raise RuntimeError("V1 signoff changed after reopening")
        print(actual)


def serve(database, port):
    with make_server(database, port) as server:
        with closing(connect(database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            initialize_demo(db)
        print(f"LISTENING http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description="Floor-check rehearsal fixtures")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("baseline")
    server = commands.add_parser("serve")
    server.add_argument("--host", required=True, choices=["127.0.0.1"])
    server.add_argument("--port", required=True, type=int)
    server.add_argument("--db", required=True)
    args = parser.parse_args()
    if args.command == "baseline":
        baseline()
    else:
        serve(args.db, args.port)


if __name__ == "__main__":
    main()
