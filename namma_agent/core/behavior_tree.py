"""A minimal behaviour tree (BT): the game-AI structure for deterministic,
inspectable decision making (docs/DECISION_LAYER.md).

A tree is built from four node types and ticked once per turn against a
*blackboard* (a plain dict holding the turn's state). Each tick returns
SUCCESS, FAILURE or RUNNING:

- :class:`Condition`  tests the blackboard. SUCCESS when true, FAILURE when not.
- :class:`Action`     does something (or records a decision) and returns its status.
- :class:`Sequence`   runs children in order and stops at the first that doesn't
                      succeed ("do all of these").
- :class:`Selector`   runs children in order and stops at the first that doesn't
                      fail ("try these until one works").

Every node a tick visits is appended to ``blackboard["trace"]`` as
``"name:STATUS"``, so the decision path can be logged, tested and shown.
No model calls, no I/O of its own: a tick costs microseconds plus whatever its
actions do.
"""
from __future__ import annotations

from typing import Callable

SUCCESS, FAILURE, RUNNING = "SUCCESS", "FAILURE", "RUNNING"


class Node:
    def __init__(self, name: str):
        self.name = name

    def tick(self, bb: dict) -> str:
        status = self._tick(bb)
        bb.setdefault("trace", []).append(f"{self.name}:{status}")
        return status

    def _tick(self, bb: dict) -> str:  # pragma: no cover - abstract
        raise NotImplementedError


class Condition(Node):
    def __init__(self, name: str, test: Callable[[dict], bool]):
        super().__init__(name)
        self.test = test

    def _tick(self, bb: dict) -> str:
        try:
            return SUCCESS if self.test(bb) else FAILURE
        except Exception:  # noqa: BLE001 — a broken condition is simply false
            return FAILURE


class Action(Node):
    """``fn(bb)`` returns a status, or None for SUCCESS."""

    def __init__(self, name: str, fn: Callable[[dict], str | None]):
        super().__init__(name)
        self.fn = fn

    def _tick(self, bb: dict) -> str:
        try:
            out = self.fn(bb)
        except Exception as exc:  # noqa: BLE001 — record it; the selector moves on
            bb.setdefault("errors", []).append(f"{self.name}: {exc}")
            return FAILURE
        return SUCCESS if out is None else out


class Sequence(Node):
    def __init__(self, name: str, *children: Node):
        super().__init__(name)
        self.children = children

    def _tick(self, bb: dict) -> str:
        for child in self.children:
            status = child.tick(bb)
            if status != SUCCESS:
                return status
        return SUCCESS


class Selector(Node):
    def __init__(self, name: str, *children: Node):
        super().__init__(name)
        self.children = children

    def _tick(self, bb: dict) -> str:
        for child in self.children:
            status = child.tick(bb)
            if status != FAILURE:
                return status
        return FAILURE
