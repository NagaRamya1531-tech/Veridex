"""SDK translation. The offline worker has no entry point to this adapter."""

import math

from openai import APIConnectionError, APIStatusError, OpenAI

from .provider import BatchResult, ProviderError


class OpenAIProvider:
    def __init__(self, client: OpenAI) -> None:
        self.client = client

    def embed(
        self, inputs: tuple[str, ...], model: str, dimensions: int, timeout: float
    ) -> BatchResult:
        try:
            response = self.client.with_options(
                max_retries=0, timeout=timeout
            ).embeddings.with_raw_response.create(
                model=model,
                input=list(inputs),
                dimensions=dimensions,
                encoding_format="float",
            )
            # SDK model parsing can turn JSON true into 1.0. Preserve wire
            # types for the engine's exact index, usage and float32 checks.
            body = response.http_response.json()
            data = body["data"]
            if not isinstance(data, list) or any(
                not isinstance(item["embedding"], list) for item in data
            ):
                raise ValueError("invalid embedding arrays")
            return BatchResult(
                body["model"],
                tuple((item["index"], tuple(item["embedding"])) for item in data),
                body["usage"]["prompt_tokens"],
                response.headers.get("x-request-id"),
            )
        except APIConnectionError:
            raise ProviderError("connection_or_timeout", retryable=True) from None
        except APIStatusError as exc:
            quota = exc.code in {"insufficient_quota", "billing_hard_limit_reached"}
            retryable = not quota and (
                exc.status_code in {408, 409, 429} or exc.status_code >= 500
            )
            try:
                delay = float(exc.response.headers.get("retry-after", "0"))
            except ValueError:
                delay = 0
            if not math.isfinite(delay) or delay < 0:
                delay = 0
            raise ProviderError(
                "quota" if quota else f"http_{exc.status_code}",
                retryable=retryable,
                retry_after=delay,
            ) from None
        except Exception:
            raise ProviderError("invalid_provider_response") from None
