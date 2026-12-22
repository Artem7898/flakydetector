"""Both supported Python versions must produce the same persisted identities."""

import pytest

from flakydetector.application import AnalyzeService
from flakydetector.reporting.baseline import Baseline, compare, create_baseline, policy_exit
from flakydetector.reporting.sarif import to_sarif


def test_fingerprint_interoperability_and_versioned_migration():
    source = "import time\ndef test_x():\n    time.sleep(1)\n"
    service = AnalyzeService()
    result = service.analyze({"test_x.py": source})
    identity = "1873b5a2590b8fac7382340b9abe6f6e6263a3eb8e4532a18bead47303077753"
    assert result.findings[0].finding_id == identity
    assert to_sarif(result)["runs"][0]["results"][0]["fingerprints"] == {
        "flakydetector/v2": identity
    }

    original = create_baseline(result, revision="83d8216", scope=".", accepted_by="test")
    base = Baseline.model_validate_json(original.model_dump_json())
    shifted = service.analyze(
        {
            "test_x.py": "\n"
            + source.replace("import time", "import time as t").replace("time.sleep", "t.sleep")
        }
    )
    updated, absent = compare(shifted, base, expected_revision="83d8216", scope=".")
    assert not absent and updated.findings[0].baseline_state == "existing"
    assert policy_exit(updated, new_only=True, fail_on="medium") == 0
    legacy = base.model_copy(update={"fingerprint_version": "1"})
    with pytest.raises(ValueError, match="migration"):
        compare(result, legacy, expected_revision="83d8216", scope=".")
    with pytest.raises(ValueError):
        Baseline.model_validate(base.model_dump(exclude={"fingerprint_version"}))
