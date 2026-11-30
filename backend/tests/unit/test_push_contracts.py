import pytest
from pydantic import ValidationError

from yrc.modules.notifications.contracts import DeviceRegister
from yrc.modules.notifications.delivery import retry_delay
from yrc.modules.notifications.providers import DisabledPush, PushFailure


@pytest.mark.parametrize("attempt,seconds", [(1, 5), (2, 10), (5, 80), (11, 3600), (100, 3600)])
def test_backoff_is_bounded(attempt, seconds):
    assert retry_delay(attempt) == seconds


def test_invalid_attempt():
    with pytest.raises(ValueError):
        retry_delay(0)


@pytest.mark.parametrize(
    "changes",
    [
        {"platform": "DESKTOP"},
        {"token": "short"},
        {"token": "sensitive token with spaces"},
        {"user_id": "spoof"},
    ],
)
def test_device_contract(changes):
    with pytest.raises(ValidationError):
        DeviceRegister(
            **{"platform": "ANDROID", "token": "synthetic-private-device-token", **changes}
        )


def test_secret_repr_and_disabled_contract():
    raw = "synthetic-private-device-token"
    assert raw not in repr(DeviceRegister(platform="WEB", token=raw))
    assert not DisabledPush().enabled
    with pytest.raises(RuntimeError):
        DisabledPush().send(raw, {})
    assert PushFailure("unexpected secret").code == "DELIVERY_FAILED"
