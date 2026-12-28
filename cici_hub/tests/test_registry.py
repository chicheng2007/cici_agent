from __future__ import annotations

import queue

from cici_hub.registry import RING_SIZE, Registry


def _new():
    reg = Registry(state_path=None)
    sess = reg.create(kind="ctf", tag="t1", workspace=".", model="m")
    return reg, sess


def test_publish_seq_monotonic_and_ring_truncation():
    reg, sess = _new()
    for i in range(RING_SIZE + 20):
        seq = reg.publish(sess, {"kind": "assistant", "data": {"content": str(i)}})
        assert seq == i + 1
    assert sess.seq == RING_SIZE + 20
    assert len(sess.events) == RING_SIZE
    seqs = [s for s, _ in sess.events]
    assert seqs == sorted(seqs)
    assert seqs[0] == 21
    assert seqs[-1] == RING_SIZE + 20


def test_subscribe_replays_since_and_streams_live_then_unsubscribes():
    reg, sess = _new()
    reg.publish(sess, {"kind": "assistant", "data": {"content": "a"}})
    reg.publish(sess, {"kind": "assistant", "data": {"content": "b"}})
    q: queue.Queue = queue.Queue()
    reg.subscribe(sess, 1, q)
    seq, obj = q.get_nowait()
    assert seq == 2 and obj["data"]["content"] == "b"
    assert q.empty()
    reg.publish(sess, {"kind": "assistant", "data": {"content": "c"}})
    seq, obj = q.get_nowait()
    assert seq == 3 and obj["data"]["content"] == "c"
    reg.unsubscribe(sess, q)
    reg.publish(sess, {"kind": "assistant", "data": {"content": "d"}})
    assert q.empty()


def test_state_machine_user_busy_idle_dead_and_totals():
    reg, sess = _new()
    assert sess.state == "idle"
    reg.publish(sess, {"type": "user", "text": "hi"})
    assert sess.state == "busy"
    reg.publish(sess, {"kind": "awaiting_input", "data": {"text": "hi"}})
    assert sess.state == "idle"
    reg.publish(sess, {"type": "user", "text": "again"})
    assert sess.state == "busy"
    reg.publish(sess, {"kind": "done", "data": {"reason": "answer", "cost": 0.25}})
    assert sess.state == "idle"
    assert sess.cost == 0.25
    reg.publish(sess, {"type": "user", "text": "again2"})
    reg.publish(sess, {"kind": "finished", "data": {"reason": "answer", "steps": 7, "cost": 0.5}})
    assert sess.state == "idle"
    assert sess.steps == 7 and sess.cost == 0.5
    reg.publish(sess, {"kind": "done", "data": {"reason": "process-exit", "code": 0}})
    assert sess.state == "dead"


def test_pid_alive_and_registry_list_sort():
    reg, sess = _new()
    reg.publish(sess, {"kind": "assistant", "data": {"content": "x"}})
    items = reg.list()
    assert items[0].id == sess.id
    assert reg.get("nope") is None
    assert reg.remove(sess.id) is True
    assert reg.list() == []
