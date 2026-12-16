"""Ablation switches from the evaluation contract (fields 2 and 5).

A1 (`a1`, `no_agent`): hard cases do not enter the agent loop. They stay
unresolved, so a missed gold change stays in the denominator.
A2 (`a2`, `no_search`): the loop runs, but transcript search is not offered
and is refused if the model calls it.
A3 (`a3`, `no_clarification`): the loop runs, but clarification is not offered
and is refused if the model calls it.

No ablation is the full agent. Callers that leave it unset keep today's behavior.
"""

from __future__ import annotations

ABLATION_NAMES = {
    "a1": "no_agent",
    "a2": "no_search",
    "a3": "no_clarification",
}

# `search_meetings` is the search tool the loop exposes. `search_transcripts`
# is the same capability under the name used in the evaluation contract; it is
# not a second tool, and A2 refuses both. Clarification is `ask_clarification`.
SEARCH_TOOLS = frozenset({"search_meetings", "search_transcripts"})
CLARIFICATION_TOOLS = frozenset({"ask_clarification"})

_ALIASES = {
    "a1": "a1",
    "no_agent": "a1",
    "a2": "a2",
    "no_search": "a2",
    "a3": "a3",
    "no_clarification": "a3",
}

_FROM_CONFIG = {
    "agent_a1": "a1",
    "agent_a2": "a2",
    "agent_a3": "a3",
}

_SYSTEM_OF = {
    "agent": "agent",
    "b1": "b1",
    "b2": "b2",
    "agent_a1": "agent",
    "agent_a2": "agent",
    "agent_a3": "agent",
}

_KNOWN = "a1, a2, a3, no_agent, no_search, no_clarification"
_KNOWN_CONFIGS = "agent, b1, b2, agent_a1, agent_a2, agent_a3"


def normalize_ablation(value: str | None) -> str | None:
    """Canonical `a1`, `a2`, or `a3`. None when no ablation was selected."""
    if value is None:
        return None
    text = str(value).strip().lower().replace("-", "_")
    if not text:
        return None
    found = _ALIASES.get(text)
    if found is None:
        raise ValueError(f"unknown ablation {value!r}; use one of {_KNOWN}")
    return found


def ablation_label(ablation: str | None) -> str | None:
    """`no_agent`, `no_search`, or `no_clarification`. None when unset."""
    canonical = normalize_ablation(ablation)
    if canonical is None:
        return None
    return ABLATION_NAMES[canonical]


def skips_agent_loop(ablation: str | None) -> bool:
    return normalize_ablation(ablation) == "a1"


def clarification_enabled(ablation: str | None) -> bool:
    """True when the loop runs and `ask_clarification` is offered.

    A1 never enters the loop. A3 removes clarification. The full agent and A2
    can ask.
    """
    if skips_agent_loop(ablation):
        return False
    return "ask_clarification" not in disabled_tools(ablation)


def disabled_tools(ablation: str | None) -> frozenset[str]:
    """Tool names the loop must not offer or run. Empty for the full agent and for A1."""
    canonical = normalize_ablation(ablation)
    if canonical is None or canonical == "a1":
        return frozenset()
    if canonical == "a2":
        return SEARCH_TOOLS
    return CLARIFICATION_TOOLS


def configuration_name(system: str, ablation: str | None) -> str:
    """`agent` plus `a2` is `agent_a2`. Baselines stay `b1` or `b2`."""
    canonical = normalize_ablation(ablation)
    if canonical is None:
        return system
    if system != "agent":
        raise ValueError("ablations apply only to the agent")
    return f"agent_{canonical}"


def split_configuration(config: str, ablation: str | None) -> tuple[str, str | None, str]:
    """Return (recorded configuration, canonical ablation, pipeline system).

    `agent_a2` records `agent_a2`, ablation `a2`, and still runs the agent
    pipeline. A baseline cannot take an ablation. A config name and an
    `--ablation` flag that disagree are an error.
    """
    if config not in _SYSTEM_OF:
        raise ValueError(f"unknown configuration {config!r}; use one of {_KNOWN_CONFIGS}")
    system = _SYSTEM_OF[config]
    implied = _FROM_CONFIG.get(config)
    chosen = normalize_ablation(ablation)
    if implied and chosen and implied != chosen:
        raise ValueError(f"config {config} is ablation {implied}, not {chosen}")
    if chosen is None:
        chosen = implied
    if chosen and system != "agent":
        raise ValueError("ablations apply only to the agent configuration")
    recorded = configuration_name(system, chosen) if system == "agent" else system
    return recorded, chosen, system
