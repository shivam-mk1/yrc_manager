"""Optional external provider. Never log/persist SDK exception messages or raw tokens."""

from typing import Protocol

from yrc.core.config import Settings


class PushFailure(Exception):
    def __init__(self, code="DELIVERY_FAILED"):
        if code not in {"INVALID_TOKEN", "DELIVERY_FAILED", "PROVIDER_AUTH"}:
            code = "DELIVERY_FAILED"
        self.code = code
        super().__init__(code)


class PushProvider(Protocol):
    enabled: bool
    disabled_code: str

    def send(self, token: str, payload: dict[str, str]) -> None: ...


class DisabledPush:
    enabled = False

    def __init__(self, code="PROVIDER_DISABLED"):
        self.disabled_code = code

    def send(self, token, payload):
        raise RuntimeError("Disabled providers cannot send")


class FCMPush:
    enabled = True
    disabled_code = "NOT_CONFIGURED"

    def __init__(self, settings: Settings):
        import firebase_admin
        from firebase_admin import credentials, messaging

        self.messaging = messaging
        credential = (
            credentials.Certificate(settings.fcm_credentials_file)
            if settings.fcm_credentials_file
            else credentials.ApplicationDefault()
        )
        options = {"httpTimeout": 10}
        if settings.fcm_project_id:
            options["projectId"] = settings.fcm_project_id
        self.app = firebase_admin.initialize_app(credential, options, name="yrc-push")

    def send(self, token, payload):
        try:
            self.messaging.send(
                self.messaging.Message(
                    token=token,
                    data=payload,
                    notification=self.messaging.Notification(
                        title="YRC KIIT",
                        body="You have a new YRC update. Open the app to view it.",
                    ),
                ),
                app=self.app,
            )
        except self.messaging.UnregisteredError as exc:
            raise PushFailure("INVALID_TOKEN") from exc
        except Exception as exc:
            # SDK exception details can include credentials/device identifiers.
            raise PushFailure() from exc


def get_provider(settings: Settings) -> PushProvider:
    if settings.push_provider == "disabled":
        return DisabledPush()
    try:
        return FCMPush(settings)
    except Exception:
        return DisabledPush("NOT_CONFIGURED")
