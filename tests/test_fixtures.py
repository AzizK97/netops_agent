import json
from typing import get_args

import pytest

from netops_agent.config import FIXTURES
from netops_agent.fabric.inventory import routers
from netops_agent.incident.models import Cause, Evidence

FILES = sorted(FIXTURES.glob("*.json"))


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_fixture_is_well_formed(path):
    fx = json.loads(path.read_text())
    ids = [Evidence(**e).id for e in fx["evidence"]]      # each item parses as Evidence
    assert len(ids) == len(set(ids)), "duplicate evidence ids"
    assert fx["expected"]["cause"] in get_args(Cause)
    assert fx["expected"]["node"] in routers()
    assert set(fx["scope"]["nodes"]) <= set(routers())
