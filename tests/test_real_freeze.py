"""The code behind the locked test must stay exactly as frozen until that test has been run."""

import json

import pytest

from scripts.locked_test import CODE, FREEZE, PROJECT_ROOT, RESULT, choices_hash, sha


@pytest.mark.skipif(not FREEZE.exists() or RESULT.exists(), reason="nothing is frozen, or the locked test is done")
def test_frozen_files_have_not_changed() -> None:
    frozen = json.loads(FREEZE.read_text())
    assert choices_hash(frozen) == frozen["choices_sha256"]
    assert {f: sha((PROJECT_ROOT / f).read_bytes()) for f in CODE} == {f: frozen["hashes"][f] for f in CODE}
