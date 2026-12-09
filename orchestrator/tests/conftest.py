import sys
import pathlib
import pytest

# Add the repository root (two levels up) to sys.path so imports like `orchestrator.middleware` work.
repo_root = pathlib.Path(__file__).resolve().parents[2]
if str(repo_root) not in sys.path:
    sys.path.append(str(repo_root))

# Skip tests that require external network access (GitHub API) during CI.
def pytest_collection_modifyitems(config, items):
    for item in items:
        if "test_graph.py" in item.nodeid:
            item.add_marker(pytest.mark.skip(reason="Network calls disabled in CI"))

