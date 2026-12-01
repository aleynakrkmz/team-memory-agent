"""Baselines that run through the same store, review and commit path as the agent.

B1 (fixed rules, no model) is `eval/b1.py`; B2 (one prompt over the whole history) is here.
"""

from app.baseline.b2 import B2Error, B2Result, run_b2

__all__ = ["B2Error", "B2Result", "run_b2"]
