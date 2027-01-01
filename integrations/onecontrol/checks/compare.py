"""Compares the published 1.0.62 with the test copy in a real Home Assistant.

    python compare.py <published source> <patched source>
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

script = Path(__file__).with_name("in_home_assistant.py")


def load(tree: str, mode: str) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "out.json"
        subprocess.run([sys.executable, str(script), str(Path(tree).resolve()), mode, str(out)], check=True, timeout=120)
        return json.loads(out.read_text())


stock, off, on = load(sys.argv[1], "off"), load(sys.argv[2], "off"), load(sys.argv[2], "hold")
assert stock["integration"] == "1.0.62" and off["integration"] == "1.0.62+rvcc12"
assert len(stock["entities"]) >= 20
for patched in (off, on):
    # Same entities, same ids, same awning state, same ordinary switch command.
    for part in ("entities", "opening", "switches", "switch_commands"):
        assert patched[part] == stock[part], part
    assert patched["switch_commands"] and "Opening" in patched["opening"].values()
    # Only the two awning sensors carry their runs, never a slide.
    assert len(patched["loads"]) == 2 and all("awning" in name for name in patched["loads"]), patched["loads"]
    one, = next(runs for name, runs in patched["loads"].items() if "front" in name)
    assert one["amps_unverified"][0] == [0.0, 5.12] and one["state"] == "extending"
    # Nothing that could move a motor, also with both cover options turned on.
    assert patched["covers"] == [] and patched["services"] == [] and patched["motor_commands"] == []
    assert patched["attempts"]["ha_onecontrol.hold_cover"] == "ServiceNotFound"
    checks = {c["check"]: c["result"] for c in patched["motor_validation"]["checks"]}
    assert checks.pop("same identity at every connection since the start") == "not_known"
    assert set(checks.values()) == {"pass"}, checks
    assert patched["motor_validation"]["observed"]["runs"][0]["state"] == "extending"
print(f"Home Assistant {off['home_assistant']}: {len(off['entities'])} entities identical, no motor command, all identity checks pass")
