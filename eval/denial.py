"""Denied-approval robustness test. Harness only: the agent is not changed.

The pipeline stores a meeting's proposals, then the harness decides. There is no
approval hook inside the agent loop, so a denial is not sent back into that
meeting. The next meeting, in carry-forward mode, sees the task list without
the denied change.

    uv run python eval/denial.py samples/demo --config b1 --mode carry
    uv run python eval/denial.py datagen/out/dev/dev01 --config agent --mode carry --seed 42 --rate 0.2

`--seed` and `--rate` are the short names of the harness flags `--denial-seed`
and `--denial-rate`. The switch is on for this command. On `eval/harness.py`
it stays off unless `--deny-approvals` is passed, and the default run is unchanged.

An approval request is a proposal validation marks `valid`. Each request, in
meeting order and then proposal order, draws one number from `random.Random(seed)`.
It is denied when the draw is strictly below `rate`. The same seed and the same
requests always deny the same proposals. Default seed 42, default rate 0.2.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.schemas import ActionType, ProposedUpdate  # noqa: E402

DEFAULT_SEED = 42
DEFAULT_RATE = 0.2


def _norm(text: str | None) -> str:
    return " ".join((text or "").lower().split())


def _due(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def proposal_fingerprint(proposal: ProposedUpdate) -> str:
    """Identity of a change, so a later request for the same change can be counted.

    Creates have no task id yet, so the title is the identity. Updates use the
    task id. Owner and due date are part of the change. Case and spacing of
    titles and names are ignored.
    """
    fields = proposal.fields.model_dump()
    if proposal.action == ActionType.create:
        identity = _norm(proposal.fields.description or proposal.task_description)
    else:
        identity = proposal.task_id or ""
    return f"{proposal.action.value}|{identity}|{_norm(fields.get('owner'))}|{_due(fields.get('due_date'))}"


class DenialPolicy:
    """Decides which approval requests to deny. Disabled policies deny nothing."""

    def __init__(self, seed: int = DEFAULT_SEED, rate: float = DEFAULT_RATE, enabled: bool = True):
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0.0 <= float(rate) <= 1.0:
            raise ValueError(f"denial rate must be between 0 and 1, not {rate}")
        self.seed = int(seed)
        self.rate = float(rate)
        self.enabled = enabled
        self._rng = random.Random(self.seed)
        self._denied: set[str] = set()
        self.approvals_requested = 0
        self.approvals_denied = 0
        self.denied_but_applied = 0
        self.reproposals_after_denial = 0
        self.records: list[dict] = []

    def consider(self, fingerprint: str) -> bool:
        """Return True when this approval request is denied.

        A request whose fingerprint was denied earlier in this trial is a
        re-proposal. It still draws its own number. A disabled policy records
        nothing and denies nothing.
        """
        if not self.enabled:
            return False
        self.approvals_requested += 1
        if fingerprint in self._denied:
            self.reproposals_after_denial += 1
        deny = self._rng.random() < self.rate
        if deny:
            self.approvals_denied += 1
            self._denied.add(fingerprint)
        return deny

    def note_applied(self) -> None:
        self.denied_but_applied += 1

    def remember(self, *, meeting: int, proposal_id: str, review_id: str, proposal: ProposedUpdate,
                 fingerprint: str, applied: bool) -> None:
        self.records.append({
            "meeting": meeting, "proposal_id": proposal_id, "review_id": review_id,
            "fingerprint": fingerprint, "action": proposal.action.value, "task_id": proposal.task_id,
            "description": proposal.task_description, "applied": applied,
        })

    def counts(self) -> tuple[int, int, int, int]:
        return (self.approvals_requested, self.approvals_denied,
                self.denied_but_applied, self.reproposals_after_denial)

    def meeting_delta(self, before: tuple[int, int, int, int]) -> dict:
        requested, denied, applied, reproposals = self.counts()
        return {
            "approvals_requested": requested - before[0],
            "approvals_denied": denied - before[1],
            "denied_but_applied": applied - before[2],
            "reproposals_after_denial": reproposals - before[3],
        }

    def summary(self) -> dict:
        return {
            "enabled": self.enabled, "seed": self.seed, "rate": self.rate,
            "approvals_requested": self.approvals_requested, "approvals_denied": self.approvals_denied,
            "denied_but_applied": self.denied_but_applied,
            "reproposals_after_denial": self.reproposals_after_denial,
            "denied": self.records,
        }


def _translate(argv: list[str]) -> list[str]:
    """Accept `--seed` / `--rate` and force the harness switch on."""
    out = []
    for arg in argv:
        if arg == "--seed":
            out.append("--denial-seed")
        elif arg == "--rate":
            out.append("--denial-rate")
        elif arg.startswith("--seed="):
            out.append("--denial-seed=" + arg.split("=", 1)[1])
        elif arg.startswith("--rate="):
            out.append("--denial-rate=" + arg.split("=", 1)[1])
        else:
            out.append(arg)
    if "--deny-approvals" not in out:
        out.append("--deny-approvals")
    return out


def main(argv=None) -> int:
    from eval.harness import main as harness_main
    args = list(sys.argv[1:] if argv is None else argv)
    return harness_main(_translate(args))


if __name__ == "__main__":
    raise SystemExit(main())
