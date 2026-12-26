import asyncio
import socket

import pytest
from agent_framework_demo import run_demo


@pytest.mark.parametrize("enabled", [False, True])
def test_synthetic_graph_routes_without_network(
    enabled: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def reject_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("This demonstration must not open network connections")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("PYDANTIC_AI_NO_VERSION_CHECK", "1")
    result = asyncio.run(run_demo(enable_draft=enabled))
    assert result["diagnostics"] == {"demo/example-service": "demo-diagnostics"}
    assert result["outcome"] == ("drafted" if enabled else "skipped")
    assert result["draft"] == ("Synthetic diagnostics require human review." if enabled else "")


def test_offline_version_check_setting_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYDANTIC_AI_NO_VERSION_CHECK", raising=False)
    with pytest.raises(RuntimeError, match="PYDANTIC_AI_NO_VERSION_CHECK"):
        asyncio.run(run_demo(enable_draft=True))
