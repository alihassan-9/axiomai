"""Case board: the shared, permission-checked workspace of one audit.

The agents of an audit never hold the whole case. Each run gets a ``ScopedState``
with only the facts that agent declared, under one of four permissions:

* **read**: the fact is frozen. Any attempt to change it, at any depth, raises at once.
  Frozen copies are made once per case and shared, so reading costs nothing per agent.
* **write**: the agent gets a private copy and may replace the fact.
* **annotate**: a list of findings the agent may only add notes to (for example
  materiality). Adding, removing, reordering or editing a finding is refused.
* undeclared: invisible. Reading it raises ``AccessViolation``.

On top of every agent's own permissions, two rules hold for the whole case:
review reasons can only be added, never removed, and once a case needs human
review no agent can switch that off. Each written fact must also pass its output
contract (type, allowed values, size), so a faulty agent cannot inject an unknown
finding code, an invalid severity or a runaway payload.

Agents talk through the board, never directly. A message is checked against the
sender's declared outbox (which topics it may send, to whom), stamped with the
sender by the board (an agent cannot forge one), capped in size and number, and
kept in the case record with who handled it.

Every coordinator decision is appended to a hash-chained journal, so the record
of why each agent ran cannot be edited afterwards without the chain breaking.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from app.finance.codes import CODES

MAX_MESSAGES = 24  # per case: a loop of agents asking each other cannot run away
MAX_PAYLOAD_BYTES = 4096  # messages carry structured facts, never documents
_MISSING = object()

# Notes an annotating agent may add to a finding (risk: materiality and labels).
ANNOTATION_KEYS = frozenset({"material", "amount_at_risk_base", "kind", "code"})


class AccessViolation(RuntimeError):
    """An agent touched a fact outside its declared permissions."""


class ContractViolation(RuntimeError):
    """An agent produced output that breaks a fact's contract or a case-wide rule."""


# --------------------------------------------------------------------------- #
# Frozen (read-only) values
# --------------------------------------------------------------------------- #
def _refuse(self, *_a, **_k):
    raise AccessViolation(f"changed '{getattr(self, '_fact', '?')}', which it may only read")


class FrozenDict(dict):
    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _refuse

    def __deepcopy__(self, memo):  # a deep copy is the caller's own, mutable copy
        return {k: copy.deepcopy(v, memo) for k, v in self.items()}

    def __copy__(self):
        return dict(self)

    def __reduce__(self):
        return (dict, (dict(self),))


class FrozenList(list):
    __setitem__ = __delitem__ = append = extend = insert = pop = remove = clear = sort = reverse = _refuse
    __iadd__ = __imul__ = _refuse

    def __deepcopy__(self, memo):
        return [copy.deepcopy(v, memo) for v in self]

    def __copy__(self):
        return list(self)

    def __reduce__(self):
        return (list, (list(self),))


def freeze(value: Any, fact: str = "") -> Any:
    """A read-only deep copy. ``fact`` names the case fact, for error messages."""
    if isinstance(value, (FrozenDict, FrozenList)):
        return value
    if isinstance(value, dict):
        frozen: Any = FrozenDict({k: freeze(v, fact) for k, v in value.items()})
    elif isinstance(value, list):
        frozen = FrozenList([freeze(v, fact) for v in value])
    elif isinstance(value, tuple):
        return tuple(freeze(v, fact) for v in value)
    elif isinstance(value, set):
        return frozenset(value)
    else:
        return value  # str, bytes, numbers, None: already immutable
    frozen.__dict__["_fact"] = fact
    return frozen


def thaw(value: Any) -> Any:
    """A plain, mutable deep copy (frozen values become ordinary dicts and lists)."""
    return copy.deepcopy(value)


# --------------------------------------------------------------------------- #
# Output contracts
# --------------------------------------------------------------------------- #
_SEVERITIES = {"info", "low", "medium", "high", "critical"}
_KINDS = {"discrepancy", "unverifiable", "signal", "policy"}
_STATUSES = {"verified", "incomplete", "discrepancies_found"}
_POLICY_CODES = {"POLICY_RULE", "POLICY_RAG"}
MAX_FINDINGS = 500
MAX_TEXT = 200_000


def _fail(key: str, why: str) -> None:
    raise ContractViolation(f"'{key}' {why}")


def _findings(catalogue_codes: bool) -> Callable[[str, Any], None]:
    def check(key: str, value: Any) -> None:
        if not isinstance(value, list) or len(value) > MAX_FINDINGS:
            _fail(key, f"must be a list of at most {MAX_FINDINGS} findings")
        for f in value:
            if not isinstance(f, dict):
                _fail(key, "must contain only finding objects")
            if f.get("severity") not in _SEVERITIES:
                _fail(key, f"has a finding with invalid severity {f.get('severity')!r}")
            if "kind" in f and f["kind"] not in _KINDS:
                _fail(key, f"has a finding with invalid kind {f['kind']!r}")
            code = f.get("code")
            if catalogue_codes and code not in CODES:
                _fail(key, f"has a finding code {code!r} that is not in the catalogue")
            if not catalogue_codes and code is not None and code not in CODES and code not in _POLICY_CODES:
                _fail(key, f"has a finding code {code!r} that is not in the catalogue")
            for text_key in ("citation", "message", "formula"):
                if len(str(f.get(text_key, ""))) > 5000:
                    _fail(key, f"has a finding whose {text_key} is over 5000 characters")
    return check


def _money(key: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= 1e13:
        _fail(key, f"must be a finite amount from 0 to 1e13, got {value!r}")


def _enum(allowed: set[str]) -> Callable[[str, Any], None]:
    def check(key: str, value: Any) -> None:
        if value not in allowed:
            _fail(key, f"must be one of {sorted(allowed)}, got {value!r}")
    return check


def _type(kind: type | tuple, max_len: int | None = None) -> Callable[[str, Any], None]:
    def check(key: str, value: Any) -> None:
        if isinstance(value, bool) and kind is not bool:
            _fail(key, "has the wrong type")
        if not isinstance(value, kind):
            _fail(key, f"must be {getattr(kind, '__name__', kind)}, got {type(value).__name__}")
        if max_len is not None and len(value) > max_len:
            _fail(key, f"is longer than {max_len}")
    return check


def _reasons(key: str, value: Any) -> None:
    if not isinstance(value, list) or len(value) > 200 or not all(isinstance(r, str) and len(r) <= 5000
                                                                  for r in value):
        _fail(key, "must be a list of at most 200 short texts")


def _risk(key: str, value: Any) -> None:
    if not isinstance(value, dict):
        _fail(key, "must be an object")
    score = value.get("score")
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        _fail(key, f"score must be an integer from 0 to 100, got {score!r}")
    if value.get("level") not in {"low", "medium", "high"}:
        _fail(key, f"level must be low, medium or high, got {value.get('level')!r}")


def _confidence(key: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        _fail(key, f"must be between 0 and 1, got {value!r}")


CONTRACTS: dict[str, Callable[[str, Any], None]] = {
    "math_findings": _findings(True),
    "control_findings": _findings(True),
    "investigation_findings": _findings(True),
    "policy_findings": _findings(False),
    "savings_amount": _money,
    "po_overcharge": _money,
    "verification_status": _enum(_STATUSES),
    "math_status": _enum(_STATUSES),
    "math_passed": _type(bool),
    "review_required": _type(bool),
    "corrected": _type(bool),
    "review_reasons": _reasons,
    "risk": _risk,
    "invoice": _type(dict),
    "investigation": _type(dict),
    "extraction_confidence": _confidence,
    "narrative": _type(str, MAX_TEXT),
    "llm_summary": _type(str, 20_000),
}


# --------------------------------------------------------------------------- #
# Case-wide rules (hold whichever agent writes)
# --------------------------------------------------------------------------- #
def _case_rules(agent: str, key: str, old: Any, new: Any) -> None:
    if key == "review_reasons" and old is not _MISSING and isinstance(old, list):
        dropped = [r for r in old if r not in (new or [])]
        if dropped:
            raise ContractViolation(f"agent '{agent}' removed review reason(s): {dropped[0][:120]}")
    if key == "review_required" and old is True and new is not True:
        raise ContractViolation(f"agent '{agent}' tried to switch off a required human review")


def _check_annotations(agent: str, key: str, old: Any, new: Any) -> None:
    old = old if isinstance(old, list) else []
    if not isinstance(new, list) or len(new) != len(old):
        raise AccessViolation(f"agent '{agent}' may only annotate '{key}', not add or remove findings")
    for before, after in zip(old, new):
        if not isinstance(after, dict):
            raise AccessViolation(f"agent '{agent}' replaced a finding in '{key}'")
        for k, v in before.items():
            if k not in after or after[k] != v:
                raise AccessViolation(f"agent '{agent}' changed '{k}' of a finding in '{key}'")
        extra = set(after) - set(before) - ANNOTATION_KEYS
        if extra:
            raise AccessViolation(f"agent '{agent}' added '{sorted(extra)[0]}' to a finding in '{key}'")


# --------------------------------------------------------------------------- #
# The scoped view
# --------------------------------------------------------------------------- #
class ScopedState(dict):
    """The view of the case one agent gets for one run."""

    def __init__(self, items: dict[str, Any], agent: str, visible: frozenset[str], writable: frozenset[str]):
        super().__init__(items)
        self._agent, self._visible, self._writes = agent, visible, writable

    def _check(self, key: Any) -> None:
        if key not in self._visible:
            raise AccessViolation(f"agent '{self._agent}' read '{key}', which it has not declared")

    def __getitem__(self, key):
        self._check(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._check(key)
        return super().get(key, default)

    def __contains__(self, key) -> bool:
        self._check(key)
        return super().__contains__(key)

    def setdefault(self, key, default=None):
        self._check(key)
        if not super().__contains__(key) and key not in self._writes:
            raise AccessViolation(f"agent '{self._agent}' wrote '{key}', which it does not own")
        return super().setdefault(key, default)

    def __setitem__(self, key, value) -> None:
        if key not in self._writes:
            raise AccessViolation(f"agent '{self._agent}' wrote '{key}', which it does not own")
        super().__setitem__(key, value)

    def pop(self, key, *default):
        if key not in self._writes:
            raise AccessViolation(f"agent '{self._agent}' removed '{key}', which it does not own")
        return super().pop(key, *default)

    def update(self, *args, **kwargs) -> None:
        for key, value in dict(*args, **kwargs).items():
            self[key] = value


@dataclass
class Message:
    id: int
    sender: str
    to: str
    topic: str
    reason: str
    payload: dict[str, Any]
    sent_at_step: int
    status: str = "pending"  # pending | handled | dropped
    handled_at_step: int | None = None
    note: str = ""


@dataclass
class CaseBoard:
    facts: dict[str, Any]
    messages: list[Message] = field(default_factory=list)
    journal: list[dict[str, Any]] = field(default_factory=list)
    runs: dict[str, int] = field(default_factory=dict)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    _frozen: dict[str, Any] = field(default_factory=dict)

    # --- running one agent --------------------------------------------------
    def _read_only(self, key: str) -> Any:
        cached = self._frozen.get(key, _MISSING)
        if cached is _MISSING:
            cached = self._frozen[key] = freeze(self.facts[key], key)
        return cached

    def view_for(self, agent: str, reads: frozenset[str], writes: frozenset[str],
                 annotates: frozenset[str] = frozenset()) -> ScopedState:
        writable = writes | annotates
        items = {}
        for key in reads | writable:
            if key in self.facts:
                items[key] = thaw(self.facts[key]) if key in writable else self._read_only(key)
        return ScopedState(items, agent, reads | writable, writable)

    def commit(self, agent: str, writes: frozenset[str], result: dict[str, Any],
               annotates: frozenset[str] = frozenset(), reads: frozenset[str] = frozenset()) -> list[str]:
        """Apply what an agent changed, refusing anything outside its permissions."""
        writable = writes | annotates
        for key in dict.keys(result):
            if key not in writable and key not in reads:
                raise AccessViolation(f"agent '{agent}' wrote '{key}', which it does not own")
            if key not in writable and dict.__getitem__(result, key) is not self._frozen.get(key, _MISSING):
                raise AccessViolation(f"agent '{agent}' replaced '{key}', which it may only read")
        changed: list[str] = []
        for key in writable:
            new = dict.get(result, key, _MISSING)
            old = self.facts.get(key, _MISSING)
            if new is old or (new is not _MISSING and old is not _MISSING and new == old):
                continue
            if key in annotates and key not in writes:
                _check_annotations(agent, key, old, new)
            _case_rules(agent, key, old, new)
            if new is not _MISSING and key in CONTRACTS:
                CONTRACTS[key](key, new)
            changed.append(key)
        for key in changed:
            new = dict.get(result, key, _MISSING)
            if new is _MISSING:
                self.facts.pop(key, None)
            else:
                self.facts[key] = new
            self._frozen.pop(key, None)  # re-frozen on the next read
        self.runs[agent] = self.runs.get(agent, 0) + 1
        return sorted(changed)

    # --- messages -----------------------------------------------------------
    def post(self, sender: str, outbox: dict[str, frozenset[str]], to: str, topic: str, reason: str,
             payload: dict[str, Any], step: int) -> Message | None:
        problem = ""
        if to not in outbox.get(topic, frozenset()):
            problem = f"'{sender}' may not send '{topic}' to '{to}'"
        elif len(self.messages) >= MAX_MESSAGES:
            problem = f"message limit of {MAX_MESSAGES} reached"
        else:
            try:
                size = len(json.dumps(payload, default=str))
            except (TypeError, ValueError):
                size = MAX_PAYLOAD_BYTES + 1
            if size > MAX_PAYLOAD_BYTES:
                problem = f"payload of {size} bytes is over the {MAX_PAYLOAD_BYTES}-byte limit"
        if problem:
            self.rejected.append({"sender": sender, "to": to, "topic": topic, "problem": problem})
            return None
        message = Message(id=len(self.messages) + 1, sender=sender, to=to, topic=topic,
                          reason=reason[:300], payload=copy.deepcopy(payload), sent_at_step=step)
        self.messages.append(message)
        return message

    def pending_for(self, agent: str) -> list[Message]:
        return [m for m in self.messages if m.to == agent and m.status == "pending"]

    def settle(self, messages: list[Message], status: str, step: int, note: str = "") -> None:
        for m in messages:
            m.status, m.handled_at_step, m.note = status, step, note

    # --- decision journal -----------------------------------------------------
    def decide(self, agent: str, reason: str, handles: list[Message]) -> dict[str, Any]:
        previous = self.journal[-1]["hash"] if self.journal else ""
        entry = {"step": len(self.journal) + 1, "agent": agent, "reason": reason,
                 "handles": [m.id for m in handles]}
        entry["hash"] = _chain(previous, entry)
        self.journal.append(entry)
        return entry

    def record(self) -> dict[str, Any]:
        return {"decisions": list(self.journal), "messages": [asdict(m) for m in self.messages],
                "rejected_messages": list(self.rejected),
                "journal_hash": self.journal[-1]["hash"] if self.journal else ""}


def _chain(previous: str, entry: dict[str, Any]) -> str:
    body = {k: entry[k] for k in ("step", "agent", "reason", "handles")}
    return hashlib.sha256((previous + json.dumps(body, sort_keys=True)).encode()).hexdigest()


def verify_journal(decisions: list[dict[str, Any]]) -> bool:
    """True when no decision in a stored journal was changed, removed or reordered."""
    previous = ""
    for i, entry in enumerate(decisions, start=1):
        if entry.get("step") != i or entry.get("hash") != _chain(previous, entry):
            return False
        previous = entry["hash"]
    return True
