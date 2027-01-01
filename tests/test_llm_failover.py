import pytest
from fastapi import HTTPException

from app.core.circuit_breaker import CircuitBreaker
from app.core.redis_client import get_redis
from app.services.llm import FailoverLLMService
from tests.fakes import FakeLLMService

MESSAGES = [{"role": "user", "content": "hi"}]
pytestmark = pytest.mark.usefixtures("clean_state")


def _service(primary: FakeLLMService, backup: FakeLLMService) -> FailoverLLMService:
    breaker = CircuitBreaker(get_redis(), failure_threshold=2, cooldown_seconds=30)
    return FailoverLLMService([("primary", primary), ("backup", backup)], breaker)


async def _collect(service: FailoverLLMService) -> list[str]:
    return [token async for token in service.stream_response(MESSAGES)]


async def test_healthy_primary_is_used() -> None:
    primary, backup = FakeLLMService(("p",)), FakeLLMService(("b",))
    assert await _service(primary, backup).generate_response(MESSAGES) == "p"
    assert backup.calls == []


async def test_fails_over_then_breaker_skips_the_dead_provider() -> None:
    primary, backup = FakeLLMService(fail_after=0), FakeLLMService(("b",))
    service = _service(primary, backup)
    for _ in range(4):
        assert await service.generate_response(MESSAGES) == "b"
    assert len(primary.calls) == 2  # the threshold; later requests skip it
    assert len(backup.calls) == 4


async def test_stream_fails_over_before_first_token() -> None:
    service = _service(FakeLLMService(fail_after=0), FakeLLMService(("b1", "b2")))
    assert await _collect(service) == ["b1", "b2"]


async def test_stream_never_switches_provider_midway() -> None:
    backup = FakeLLMService(("b",))
    service = _service(FakeLLMService(("p1", "p2"), fail_after=1), backup)
    received: list[str] = []
    with pytest.raises(RuntimeError):
        async for token in service.stream_response(MESSAGES):
            received.append(token)
    assert received == ["p1"]
    assert backup.calls == []


async def test_all_providers_down_is_503() -> None:
    service = _service(FakeLLMService(fail_after=0), FakeLLMService(fail_after=0))
    with pytest.raises(HTTPException) as error:
        await service.generate_response(MESSAGES)
    assert error.value.status_code == 503
