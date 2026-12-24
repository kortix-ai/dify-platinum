from typing import Any

from dify_plugin import ToolProvider
from dify_plugin.entities.credential import CredentialCheckResult
from dify_plugin.errors.tool import ToolProviderCredentialValidationError
from platinum import (
    AuthenticationError,
    ForbiddenError,
    PlatinumConnectionError,
    PlatinumError,
    PlatinumTimeoutError,
    RateLimitError,
    ServerError,
)

from _client import describe_error, platinum_client

# Outcomes Dify can classify when it asks for a detailed credential check. An older Dify,
# which only knows valid or invalid, shows the reason code as the error.
_UNAVAILABLE = (
    (RateLimitError, "provider_rate_limited"),
    (PlatinumTimeoutError, "provider_timeout"),
    (PlatinumConnectionError, "provider_network_error"),
    (ServerError, "provider_unavailable"),
)


class PlatinumProvider(ToolProvider):
    def _validate_credentials(self, credentials: dict[str, Any]) -> CredentialCheckResult | None:
        try:
            with platinum_client(credentials) as client:
                # Listing one sandbox needs the same access the tools need (sandboxes:read
                # at least) and creates nothing.
                client.sandboxes.list(limit=1)
        except (AuthenticationError, ForbiddenError):
            return CredentialCheckResult(status="invalid", reason_code="credential_invalid", retryable=False)
        except PlatinumError as e:
            for error_type, reason in _UNAVAILABLE:
                if isinstance(e, error_type):
                    return CredentialCheckResult(
                        status="temporarily_unavailable", reason_code=reason, retryable=True
                    )
            raise ToolProviderCredentialValidationError(describe_error(e)) from e
        except ValueError as e:
            # A missing key or a base URL that is not https.
            raise ToolProviderCredentialValidationError(str(e)) from e
        return None
