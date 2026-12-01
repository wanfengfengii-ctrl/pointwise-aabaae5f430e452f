import argparse
import json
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


def floor_check():
    """The documented scene: A, read [1,1], B, close; the desk signs on B alone."""
    with prepared_pair() as pair:
        registration = {"check_id": "check-1", "session_id": "day", "lead_id": pair.lead["lead_id"]}
        for peer in (pair.room, pair.desk):
            reply = call(peer, "POST", "/floor-checks", **registration)
            if reply != {"check_id": "check-1", "policy": "wait"}:
                raise RuntimeError(f"unexpected floor-check registration: {reply}")
        pending = {}
        for request in room_requests("check-1"):
            reply = call(pair.room, "POST", "/floor-checks/room", **request)
            if reply["request_id"] != request["request_id"]:
                raise RuntimeError(f"room reply lost its request id: {reply}")
            pending[request["request_id"]] = reply["record"]
        # The desk can receive the originals in any order; closing and the reading arrive first.
        for name in ("end", "reading"):
            call(pair.desk, "POST", "/floor-checks/import", check_id="check-1", record=pending[name])
        status = call(pair.desk, "GET", "/floor-checks", check_id="check-1")
        if status["missing"] != [2]:
            raise RuntimeError(f"desk should still owe step 2: {status}")
        refused, _ = request_json(pair.desk.base, "POST", "/floor-checks/sign",
                                  body={"check_id": "check-1", "request_id": "sheet"})
        if refused != 202:
            raise RuntimeError(f"desk signed before step B arrived: {refused}")
        call(pair.desk, "POST", "/floor-checks/import", check_id="check-1", record=pending["B"])
        signed = call(pair.desk, "POST", "/floor-checks/sign", check_id="check-1", request_id="sheet")
        review = signed["sheet"]["review"]
        # The prefix arrives only after signing and must not change the sheet.
        call(pair.desk, "POST", "/floor-checks/import", check_id="check-1", record=pending["A"])
        pair.desk.restart()
        archived = call(pair.desk, "GET", "/signoffs", sheet_no=signed["sheet"]["sheet_no"])
        if archived != signed or call(pair.desk, "POST", "/floor-checks/sign",
                                      check_id="check-1", request_id="sheet") != signed:
            raise RuntimeError("floor-check sheet changed after reopening or replay")
        actual = {"signed_point": review["positions"]["lin"], "floor_check": review["floor_check"],
                  "counted_steps": review["floor_check"]["step_ids"]}
        expected = {"signed_point": [2, 1],
                    "floor_check": {"check_id": "check-1", "reading_id": "reading", "point": [1, 1],
                                    "cutoff_seq": 1, "last_seq": 2, "step_ids": ["B"]},
                    "counted_steps": ["B"]}
        if actual != expected:
            raise RuntimeError(f"floor-check scene changed: {actual}")
        print("POINTWISE_SCENARIO " + json.dumps({
            "case_id": "V9",
            "input": {"A": pending["A"], "reading": pending["reading"], "B": pending["B"],
                      "close": pending["end"]},
            "expected": [2, 1], "actual": actual["signed_point"],
            "downstream_expected": ["B"], "downstream_actual": actual["counted_steps"],
            "code_paths": ["room/checks.py", "room/desk.py", "rehearsal/http.py"],
            "oracle": "交读在 [1,1]，其后只有 B 右移一步，签单得 [2,1] 且实做号只计 B；迟到前缀不改原单。",
        }, ensure_ascii=True, sort_keys=True, separators=(",", ":")))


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
    commands.add_parser("floor-check")
    server = commands.add_parser("serve")
    server.add_argument("--host", required=True, choices=["127.0.0.1"])
    server.add_argument("--port", required=True, type=int)
    server.add_argument("--db", required=True)
    args = parser.parse_args()
    if args.command == "baseline":
        baseline()
    elif args.command == "floor-check":
        floor_check()
    else:
        serve(args.db, args.port)


if __name__ == "__main__":
    main()
