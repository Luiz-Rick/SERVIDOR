import json
import os
import base64
from email.message import EmailMessage
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


_RESEND_EMAILS_URL = "https://api.resend.com/emails"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
_REQUEST_TIMEOUT_SECONDS = 10
_EMAIL_PHASES = {"prepare_request", "request", "http_response"}
_PROVIDER_ERROR_NAMES = {
    "invalid_idempotency_key",
    "validation_error",
    "missing_api_key",
    "restricted_api_key",
    "email_above_quota",
    "invalid_permission",
    "suspended_api_key",
    "not_found",
    "method_not_allowed",
    "concurrent_idempotent_requests",
    "invalid_idempotent_request",
    "resource_locked",
}


class EmailProviderConfigurationError(RuntimeError):
    pass


class EmailProviderError(RuntimeError):
    def __init__(
        self,
        phase,
        exception_type,
        http_status=None,
        errno=None,
        provider_error=None,
    ):
        self.phase = phase if phase in _EMAIL_PHASES else "request"
        self.exception_type = exception_type
        self.http_status = (
            http_status
            if type(http_status) is int and 100 <= http_status <= 599
            else None
        )
        self.errno = errno if type(errno) is int and 0 <= errno <= 999999 else None
        self.provider_error = provider_error
        super().__init__("Email provider request failed")


def get_resend_config():
    api_key = (os.getenv("RESEND_API_KEY") or "").strip()
    from_email = (os.getenv("RESEND_FROM_EMAIL") or "").strip()
    reply_to = (os.getenv("RESEND_REPLY_TO") or "").strip()
    if not api_key or not from_email:
        raise EmailProviderConfigurationError(
            "Resend API key and sender must be configured."
        )
    return {
        "api_key": api_key,
        "from_email": from_email,
        "reply_to": reply_to or None,
    }


def get_gmail_config():
    """Return Gmail OAuth configuration, or None when it is not configured."""
    sender = (os.getenv("GMAIL_SENDER_EMAIL") or "").strip()
    client_id = (os.getenv("GMAIL_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("GMAIL_CLIENT_SECRET") or "").strip()
    refresh_token = (os.getenv("GMAIL_REFRESH_TOKEN") or "").strip()
    if not any((sender, client_id, client_secret, refresh_token)):
        return None
    if not all((sender, client_id, client_secret, refresh_token)):
        raise EmailProviderConfigurationError(
            "Gmail sender and OAuth credentials must be configured."
        )
    return {
        "sender": sender,
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
    }


def send_gmail_email(config, recipient, subject, text, html=None):
    """Send a plain-text message through Gmail API over HTTPS."""
    phase = "prepare_request"
    try:
        token_data = urlencode(
            {
                "client_id": config["client_id"],
                "client_secret": config["client_secret"],
                "refresh_token": config["refresh_token"],
                "grant_type": "refresh_token",
            }
        ).encode("ascii")
        token_request = Request(
            _GOOGLE_TOKEN_URL,
            data=token_data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        phase = "request"
        with urlopen(token_request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
            token_body = json.loads(response.read().decode("utf-8"))
        access_token = token_body.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise EmailProviderError("http_response", "InvalidOAuthResponse")

        message = EmailMessage()
        message["From"] = f"LocaJá <{config['sender']}>"
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(text)
        if html:
            message.add_alternative(html, subtype="html")
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("=")
        request = Request(
            _GMAIL_SEND_URL,
            data=json.dumps({"raw": raw}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        phase = "request"
        with urlopen(request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
            status = response.status
        if not 200 <= status < 300:
            raise EmailProviderError("http_response", "UnexpectedHTTPStatus", http_status=status)
    except EmailProviderError:
        raise
    except HTTPError as error:
        error.close()
        raise EmailProviderError("http_response", type(error).__name__, http_status=error.code) from None
    except (URLError, OSError, TimeoutError) as error:
        cause = error.reason if isinstance(error, URLError) else error
        raise EmailProviderError(phase, type(cause).__name__, errno=getattr(cause, "errno", None)) from None
    except Exception as error:
        raise EmailProviderError(phase, type(error).__name__) from None


def send_email(config, recipient, subject, text):
    phase = "prepare_request"
    try:
        payload_data = {
            "from": config["from_email"],
            "to": [recipient],
            "subject": subject,
            "text": text,
        }
        if config.get("reply_to"):
            payload_data["reply_to"] = config["reply_to"]
        payload = json.dumps(payload_data).encode("utf-8")
        request = Request(
            _RESEND_EMAILS_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {config['api_key']}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        phase = "request"
        with urlopen(request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
            status = response.status

        phase = "http_response"
        if not 200 <= status < 300:
            raise EmailProviderError(
                phase, "UnexpectedHTTPStatus", http_status=status
            )
    except EmailProviderError:
        raise
    except HTTPError as error:
        provider_error = None
        try:
            body = json.loads(error.read().decode("utf-8"))
            candidate = body.get("name") or body.get("type")
            if candidate in _PROVIDER_ERROR_NAMES:
                provider_error = candidate
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            pass
        error.close()
        raise EmailProviderError(
            "http_response",
            type(error).__name__,
            http_status=error.code,
            provider_error=provider_error,
        ) from None
    except (URLError, OSError, TimeoutError) as error:
        cause = error.reason if isinstance(error, URLError) else error
        errno = getattr(cause, "errno", None)
        raise EmailProviderError(
            phase,
            type(cause).__name__,
            errno=errno,
        ) from None
    except Exception as error:
        raise EmailProviderError(phase, type(error).__name__) from None
