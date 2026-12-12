"""A standalone example of registering a custom tool and validating its output."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handoff_check import Workspace


def count_lines(ticket):
    # Worker implementation. A model or a remote tool can also return bytes.
    lines = ticket.inputs["orders.txt"].decode().splitlines()
    return str(len(set(lines))).encode()


def verify_unique(ticket, candidate):
    parsed = dict.fromkeys(ticket.inputs["orders.txt"].splitlines())
    return candidate == str(len(parsed)).encode()


def run():
    with tempfile.TemporaryDirectory() as folder:
        ws = Workspace(folder)
        ws.file("orders.txt").write_bytes(b"X12\nX13\nX12\n")
        ws.add("orders", "统计不同订单号", {"aggregation": "unique", "check": 1},
               inputs=["orders.txt"])
        job = ws.claim("orders", "agent-1")
        ws.deliver(job, count_lines(job), verify_unique)
        assert ws.read("orders") == b"2"
        print("初始订单数", ws.read("orders").decode())

        ws.file("orders.txt").write_bytes(b"X12\nX13\nX12\nX14\n")
        successor = Workspace(folder)
        view = successor.plan()[0]
        print("交接决策", view["action"], view["reason"])
        job = successor.claim("orders", "agent-2")
        successor.deliver(job, count_lines(job), verify_unique)
        assert successor.read("orders") == b"3"
        print("复核订单数", successor.read("orders").decode())


if __name__ == "__main__":
    run()
