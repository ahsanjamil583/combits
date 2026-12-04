import asyncio
import json
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import Settings
from backend.database.store import Store
from backend.schemas.execution import Area

T = TypeVar("T", bound=BaseModel)


class ModelError(Exception):
    pass


class ModelConfigurationError(ModelError):
    pass


def retry_delay(value: str | None, retry_index: int) -> float:
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            try:
                instant = parsedate_to_datetime(value)
                if instant.tzinfo is None:
                    instant = instant.replace(tzinfo=UTC)
                return max(0, (instant - datetime.now(UTC)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return min(2**retry_index, 8)


def response_metadata(body: object) -> dict:
    fields = {"input_tokens": None, "output_tokens": None, "total_tokens": None, "model": None}
    if isinstance(body, dict):
        if isinstance(body.get("model"), str) and body["model"]:
            fields["model"] = body["model"]
        usage = body.get("usage")
        if isinstance(usage, dict):
            for key, name in (
                ("prompt_tokens", "input_tokens"),
                ("completion_tokens", "output_tokens"),
                ("total_tokens", "total_tokens"),
            ):
                value = usage.get(key)
                if type(value) is int and 0 <= value < 2**63:
                    fields[name] = value
    return fields


class ModelService:
    def __init__(self, settings: Settings, store: Store, client: httpx.AsyncClient):
        self.settings = settings
        self.store = store
        self.client = client

    async def complete_json(
        self,
        *,
        run_id: int,
        area: Area,
        messages: list[dict[str, str]],
        schema: type[T],
        deadline: float,
        call_limit: int | None,
        validation_context: dict | None = None,
        max_completion_tokens: int | None = None,
    ) -> T:
        if not self.settings.has_model_access:
            raise ModelConfigurationError("Set GROQ_API_KEY or RELIEFOPS_API_KEY for the configured provider.")

        payload = {
            "model": self.settings.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
        if self.settings.json_mode == "json_schema":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "strict": False, "schema": schema.model_json_schema()},
            }
        if self.settings.reasoning_effort != "none" and self.settings.model.startswith("openai/gpt-oss-"):
            payload["reasoning_effort"] = self.settings.reasoning_effort
        if max_completion_tokens is not None:
            payload['max_completion_tokens'] = max_completion_tokens
        url = str(self.settings.api_base_url).rstrip("/") + "/chat/completions"
        key = self.settings.api_key.get_secret_value() if self.settings.api_key else ""
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        if key and any(key in message['content'] for message in messages):
            raise ModelConfigurationError("The model API credential appears in the input. Remove it before submitting.")

        for attempt in range(self.settings.model_retries + 1):
            if monotonic() >= deadline:
                raise TimeoutError("Execution deadline reached before the model request.")
            number = self.store.reserve_call(run_id, area, payload, call_limit)
            if number is None:
                raise ModelError("Model-call budget exhausted.")

            started = monotonic()
            record = {
                **response_metadata(None),
                "output": None, "http_status": None, "status": "interrupted", "error": None,
            }
            wait = None
            try:
                timeout = min(self.settings.request_timeout, deadline - monotonic())
                async with asyncio.timeout(timeout):
                    response = await self.client.post(url, json=payload, headers=headers, timeout=timeout)
                output = response.text.replace(key, "[redacted]") if key else response.text
                record.update(output=output, http_status=response.status_code)
                try:
                    body = json.loads(output)
                except ValueError:
                    body = None
                record.update(response_metadata(body))
                if not response.is_success:
                    record.update(status="http_error", error=f"Model provider returned HTTP {response.status_code}.")
                    if response.status_code == 429 or response.status_code >= 500:
                        wait = retry_delay(response.headers.get("retry-after"), attempt)
                    elif response.status_code == 400 and payload['response_format']['type'] == 'json_schema':
                        provider_error = body.get('error', {}) if isinstance(body, dict) else {}
                        code = provider_error.get('code') if isinstance(provider_error, dict) else None
                        detail = provider_error.get('message', '') if isinstance(provider_error, dict) else ''
                        if code == 'json_validate_failed' or isinstance(detail, str) and any(
                            term in detail.lower() for term in ('json_schema', 'response_format', 'json schema')
                        ):
                            schema_prompt = 'Return JSON conforming to this schema: ' + json.dumps(schema.model_json_schema(), separators=(',', ':'))
                            payload = payload | {'response_format': {'type': 'json_object'},
                                                 'messages': [{'role': 'system', 'content': schema_prompt}, *messages]}
                            wait = 0
                else:
                    try:
                        choice = body['choices'][0]
                        if choice.get('finish_reason') == 'length':
                            raise ValueError('The provider reached its output limit.')
                        content = choice['message']['content']
                        result = schema.model_validate_json(content, context=validation_context)
                    except (AttributeError, KeyError, IndexError, TypeError, ValueError, ValidationError) as exc:
                        error = str(exc) if isinstance(exc, ValueError) and str(exc) == 'The provider reached its output limit.' else 'Provider response did not match the JSON schema.'
                        record.update(status="malformed_output", error=error)
                        wait = 0
                    else:
                        record["status"] = "success"
                        return result
            except (TimeoutError, httpx.TimeoutException):
                record.update(status="timeout", error="Model request timed out.")
                wait = retry_delay(None, attempt)
            except asyncio.CancelledError:
                record.update(status="interrupted", error="Execution cancelled while awaiting the provider; usage may be unavailable.")
                raise
            except httpx.RequestError:
                record.update(status="network_error", error="Unable to connect to the model provider.")
                wait = retry_delay(None, attempt)
            finally:
                record["duration_seconds"] = monotonic() - started
                self.store.finish_call(number, record)

            if wait is None or attempt == self.settings.model_retries:
                raise ModelError(record["error"])
            if wait >= deadline - monotonic():
                raise ModelError(f"{record['error']} There is no time for the retry within the execution deadline.")
            await asyncio.sleep(wait)

        raise AssertionError("Model attempt loop exited without a result")
