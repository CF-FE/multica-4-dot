"""Walk one frozen history using evidence and policy supplied by its adapter."""
from dataclasses import dataclass
from hashlib import sha256

from .engine import require


@dataclass(frozen=True)
class HistoryResult:
    candidate: str
    qualified: bool
    evaluations: list
    policy_sha256: str


def scan_history(start, *, scope, read_policy, select_scope, read_standard, evaluate, predecessor, successor):
    """Read latest to oldest, stopping at the first qualifying candidate.

    select_scope opens the candidate and returns its frozen scope. read_standard
    returns its standard and a comparison key for the reference. evaluate uses
    that standard and the captured policy bytes, and returns a bool and a
    receipt. Missing, unknown or conflicting evidence must raise. The adapter
    supplies reads only, including the lookup of the unique successor.
    """
    policy = read_policy()
    current = start
    seen = set()
    evaluations = []
    reference = None
    while True:
        require(current not in seen, "cycle in candidate history")
        seen.add(current)
        require(select_scope(current) == scope, "different frozen candidate scope")
        standard, identity = read_standard(current)
        if evaluations:
            require(reference == identity, "different measurement reference")
        reference = identity
        qualified, receipt = evaluate(current, standard, policy)
        require(type(qualified) is bool, "unknown candidate evaluation")
        evaluations.append(receipt)
        if qualified:
            break
        prior = predecessor(current)
        if prior is None:
            break
        require(successor(prior) == current, "ambiguous candidate lineage")
        current = prior
    require(read_policy() == policy, "quality policy changed during recheck")
    return HistoryResult(current, qualified, evaluations, sha256(policy).hexdigest())
