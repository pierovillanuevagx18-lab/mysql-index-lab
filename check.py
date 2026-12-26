"""CI check: the ranking must hold on any machine, so it compares pages, not time."""

import json
import sys
from pathlib import Path

results = json.loads(Path(sys.argv[1]).read_text())
pages = {name: r["pages_read"] for name, r in results.items()}
assert pages["composite, covering"] < pages["composite, equality first"]
assert pages["composite, equality first"] < pages["three single-column indexes"]
assert pages["composite, equality first"] < pages["no index"]
assert (
    results["composite, equality first"]["index_mb"]
    < results["three single-column indexes"]["index_mb"]
)
print("The composite index wins:", pages)
