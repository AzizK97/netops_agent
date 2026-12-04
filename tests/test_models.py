import pytest
from pydantic import ValidationError

from netops_agent.incident.models import Diagnosis, Evidence, EvidenceLog, Proposal

GOOD = dict(node="leaf2", peer="eth1", cause="config_drift",
            summary="neighbor eth1 removed", evidence=["E1"], confidence=0.9)


def test_valid_diagnosis():
    assert Diagnosis(**GOOD).node == "leaf2"


@pytest.mark.parametrize("field, bad", [
    ("node", "leaf9"),              # not in the inventory
    ("cause", "cosmic_rays"),       # not in the vocabulary
    ("confidence", 85),             # percent instead of 0..1
])
def test_diagnosis_rejects(field, bad):
    with pytest.raises(ValidationError):
        Diagnosis(**{**GOOD, field: bad})


def test_proposal_only_allows_known_actions():
    with pytest.raises(ValidationError):
        Proposal(action="run_command", node="leaf2", rationale="x")


def test_evidence_ids_continue_from_start():
    log = EvidenceLog(start=6)
    e = log.add(Evidence(tool="t", summary="s"))
    assert e.id == "E7"
