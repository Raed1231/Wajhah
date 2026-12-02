"""Shared model connection (Gemini, or any OpenAI-compatible server), schema validation and strictly bounded async
attempts.

WAJHAH_AI_PROVIDER picks the provider: `gemini` (default; GEMINI_API_KEY, GEMINI_MODEL) or `openai_compatible`
(WAJHAH_AI_BASE_URL over https, WAJHAH_AI_MODEL, WAJHAH_AI_API_KEY). Either way every answer is held to the same
fixed schema and validated here; keys are read from backend/.env and never logged."""
import asyncio
import json
import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from observability import add_attempt, logger, measure, request_id
from request_deadline import REQUEST_TIMEOUT_SECONDS, remaining_seconds, request_budget
from service_errors import ServiceError

load_dotenv(Path(__file__).with_name('.env'))
PROVIDER = os.getenv('WAJHAH_AI_PROVIDER', 'gemini').strip().lower() or 'gemini'
if PROVIDER not in ('gemini', 'openai_compatible'):
    raise RuntimeError('WAJHAH_AI_PROVIDER must be gemini or openai_compatible')
MODEL = os.getenv('WAJHAH_AI_MODEL', '').strip() if PROVIDER == 'openai_compatible' else os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite')
MAX_ATTEMPTS = 2
RETRY_DELAY_SECONDS = 0.5
_client = None
_http_client = None


def get_client():
    global _client, _http_client
    if _client is None:
        key = os.getenv('GEMINI_API_KEY')
        if not key:
            raise ServiceError('AI_NOT_CONFIGURED', 503, 'خدمة التحليل غير مهيأة على الخادم.')
        _http_client = httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS)
        _client = genai.Client(api_key=key, http_options=types.HttpOptions(
            timeout=int(REQUEST_TIMEOUT_SECONDS * 1000),
            retry_options=types.HttpRetryOptions(attempts=1),
            httpx_async_client=_http_client,
        ))
        logger.info('ai_client_ready request_id=%s model=%s timeout_s=%.1f max_attempts=%d transport=httpx',
                    request_id(), MODEL, REQUEST_TIMEOUT_SECONDS, MAX_ATTEMPTS)
    return _client


async def close_client():
    global _client, _http_client, _openai_http
    client, http_client = _client, _http_client
    if _openai_http is not None:
        await _openai_http.aclose()
        _openai_http = None
    _client, _http_client = None, None
    try:
        if client is not None:
            await client.aio.aclose()
    finally:
        # The caller owns the HTTP client supplied to the SDK.
        if http_client is not None:
            await http_client.aclose()


def classify_error(error):
    code = getattr(error, 'code', None)
    if isinstance(error, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)) or code in (408, 504):
        return ServiceError('AI_TIMEOUT', 504, 'انتهت مهلة التحليل. يمكنك إعادة المحاولة.', True)
    if code == 503:
        return ServiceError('AI_OVERLOADED', 503, 'خدمة الذكاء الاصطناعي مزدحمة مؤقتًا. حاول بعد قليل.', True)
    if code == 429:
        return ServiceError('AI_RATE_LIMITED', 429, 'تم بلوغ حد طلبات خدمة التحليل. حاول لاحقًا.', True)
    if isinstance(error, httpx.TransportError):
        return ServiceError('AI_CONNECTION_ERROR', 502, 'تعذّر اتصال الخادم بخدمة التحليل.', True)
    return ServiceError('AI_UPSTREAM_ERROR', 502, 'تعذّر إكمال الطلب لدى خدمة التحليل.', code in (500, 502))


async def generate(schema, system_instruction, contents, stage):
    # Share one deadline across stages, attempts and backoff. Direct calls
    # receive the same bounded budget.
    with request_budget():
        return await _generate(schema, system_instruction, contents, stage)


async def _generate(schema, system_instruction, contents, stage):
    if PROVIDER == 'openai_compatible':
        return await _generate_openai(schema, system_instruction, contents, stage)
    client = get_client()
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        response_mime_type='application/json',
        # SDK 2.30's legacy conversion emits unsupported additional_properties fields.
        # Pass JSON Schema directly and enforce strict validation on the server.
        response_json_schema=schema.model_json_schema(),
        temperature=0,
        max_output_tokens=2300,
    )
    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = remaining_seconds()
        if remaining <= 0:
            raise ServiceError('AI_TIMEOUT', 504, 'انتهت مهلة الطلب. يمكنك إعادة المحاولة.', True)
        config.http_options = types.HttpOptions(timeout=max(1, int(remaining * 1000)))
        add_attempt(MODEL)
        start = time.perf_counter()
        try:
            with measure(stage):
                response = await asyncio.wait_for(client.aio.models.generate_content(
                    model=MODEL, contents=contents, config=config,
                ), timeout=remaining)
        except ServiceError:
            raise
        except (errors.APIError, httpx.HTTPError, asyncio.TimeoutError, TimeoutError) as error:
            problem = classify_error(error)
            source = ('provider' if isinstance(error, errors.APIError) else
                      'transport' if isinstance(error, httpx.HTTPError) else 'local_deadline')
            # Provider error text may expose request data or URLs; log metadata only.
            logger.warning('ai_failure request_id=%s stage=%s model=%s attempt=%d exception=%s provider_code=%s code=%s source=%s timeout_s=%.1f elapsed_ms=%.1f',
                           request_id(), stage, MODEL, attempt, type(error).__name__, getattr(error, 'code', None), problem.code,
                           source, remaining, (time.perf_counter() - start) * 1000)
            # Retry explicit transient provider errors only; never replay timeouts,
            # quota, malformed output or ambiguous transport failures.
            if getattr(error, 'code', None) in (500, 502, 503) and attempt < MAX_ATTEMPTS:
                with measure('retry_wait'):
                    await asyncio.sleep(min(RETRY_DELAY_SECONDS, remaining_seconds()))
                continue
            raise problem from None
        try:
            if not response.text:
                raise ValueError('Empty structured response')
            result = schema.model_validate_json(response.text)
        except (ValidationError, ValueError, TypeError, AttributeError, json.JSONDecodeError) as error:
            # Which rule broke (field path and error type), never the values: they can hold the user's words.
            where = ','.join(f"{'.'.join(str(part) for part in item['loc'])}:{item['type']}" for item in error.errors()[:3]) \
                if isinstance(error, ValidationError) else type(error).__name__
            logger.warning('ai_invalid_response request_id=%s stage=%s where=%s', request_id(), stage, where[:200])
            raise ServiceError('AI_INVALID_RESPONSE', 502, 'وصلت نتيجة تحليل غير مكتملة. حاول مجددًا.', True) from None
        return result
    raise AssertionError('Unreachable retry state')


# --- OpenAI-compatible provider -----------------------------------------------------------------------------

class ProviderHTTPError(Exception):
    """A non-2xx answer from the provider: only its status code is kept (its body may echo request data)."""

    def __init__(self, code):
        super().__init__(f'provider status {code}')
        self.code = code


_openai_http = None
_schema_mode = {'json_schema': True}  # falls back to json_object once if the server refuses structured schemas


def _openai_settings():
    base = os.getenv('WAJHAH_AI_BASE_URL', '').strip().rstrip('/')
    key = os.getenv('WAJHAH_AI_API_KEY', '').strip()
    if not base.startswith('https://') or not key or not MODEL:
        raise ServiceError('AI_NOT_CONFIGURED', 503, 'خدمة التحليل غير مهيأة على الخادم.')
    return base, key


def _openai_client():
    global _openai_http
    if _openai_http is None:
        _openai_http = httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS)
    return _openai_http


def _answer_text(payload):
    text = payload['choices'][0]['message']['content'] or ''
    text = text.strip()
    if text.startswith('```'):
        # Some models wrap JSON in a code fence even when asked for JSON only.
        text = text.split('\n', 1)[1] if '\n' in text else ''
        text = text.rsplit('```', 1)[0]
    text = text.strip()
    if not text.startswith('{') and '{' in text and text.endswith('}'):
        # A line of prose before the object (seen once in 103 DeepSeek answers, 2 Dec): keep the object only. What is
        # kept is still parsed and validated against the schema like any other answer.
        text = text[text.index('{'):]
    return text


async def _generate_openai(schema, system_instruction, contents, stage):
    if not isinstance(contents, str):
        # Attachments (images, PDFs) are sent as Gemini parts; this provider path takes text only.
        raise ServiceError('AI_UNSUPPORTED_INPUT', 400, 'تحليل المرفقات غير متاح مع مزوّد الذكاء الحالي. اكتب الشكوى نصًا.')
    base, key = _openai_settings()
    json_schema = schema.model_json_schema()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = remaining_seconds()
        if remaining <= 0:
            raise ServiceError('AI_TIMEOUT', 504, 'انتهت مهلة الطلب. يمكنك إعادة المحاولة.', True)
        structured = _schema_mode['json_schema']
        # Not every server holds the model to the schema (seai-x/DeepSeek, 2 Dec: required fields left out), so the
        # schema and its required fields are also written into the instructions.
        required = sorted(set(json_schema.get('required', [])) | {key for key in ('reason', 'evidence_ids', 'question') if key in json_schema.get('properties', {})})
        system = (system_instruction + '\nأعد كائن JSON واحدًا فقط يطابق هذا المخطط، بدون أي نص آخر. اكتب كل الحقول الواردة فيه'
                  + (f" (ومنها: {', '.join(required)})" if required else '') + ' بقيمها الصحيحة حسب القرار:\n'
                  + json.dumps(json_schema, ensure_ascii=False, separators=(',', ':')))
        body = {
            'model': MODEL, 'temperature': 0, 'max_tokens': 2300,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': contents}],
            'response_format': ({'type': 'json_schema', 'json_schema': {'name': schema.__name__, 'schema': json_schema, 'strict': False}}
                                if structured else {'type': 'json_object'}),
        }
        add_attempt(MODEL)
        start = time.perf_counter()
        try:
            with measure(stage):
                response = await asyncio.wait_for(_openai_client().post(
                    f'{base}/chat/completions', json=body, headers={'Authorization': f'Bearer {key}'}), timeout=remaining)
            if response.status_code == 400 and structured:
                # The server does not take json_schema: use plain JSON mode with the schema in the instructions.
                _schema_mode['json_schema'] = False
                logger.warning('ai_schema_mode request_id=%s stage=%s model=%s mode=json_object', request_id(), stage, MODEL)
                continue
            if response.status_code >= 400:
                raise ProviderHTTPError(response.status_code)
            text = _answer_text(response.json())
        except ServiceError:
            raise
        except (ProviderHTTPError, httpx.HTTPError, asyncio.TimeoutError, TimeoutError) as error:
            problem = classify_error(error)
            source = 'provider' if isinstance(error, ProviderHTTPError) else 'transport' if isinstance(error, httpx.HTTPError) else 'local_deadline'
            logger.warning('ai_failure request_id=%s stage=%s model=%s attempt=%d exception=%s provider_code=%s code=%s source=%s timeout_s=%.1f elapsed_ms=%.1f',
                           request_id(), stage, MODEL, attempt, type(error).__name__, getattr(error, 'code', None), problem.code,
                           source, remaining, (time.perf_counter() - start) * 1000)
            if getattr(error, 'code', None) in (500, 502, 503) and attempt < MAX_ATTEMPTS:
                with measure('retry_wait'):
                    await asyncio.sleep(min(RETRY_DELAY_SECONDS, remaining_seconds()))
                continue
            raise problem from None
        except (KeyError, IndexError, TypeError, ValueError):
            logger.warning('ai_invalid_response request_id=%s stage=%s where=envelope', request_id(), stage)
            raise ServiceError('AI_INVALID_RESPONSE', 502, 'وصلت نتيجة تحليل غير مكتملة. حاول مجددًا.', True) from None
        try:
            if not text:
                raise ValueError('Empty structured response')
            return schema.model_validate_json(text)
        except (ValidationError, ValueError, TypeError, AttributeError, json.JSONDecodeError) as error:
            where = ','.join(f"{'.'.join(str(part) for part in item['loc'])}:{item['type']}" for item in error.errors()[:3]) \
                if isinstance(error, ValidationError) else type(error).__name__
            logger.warning('ai_invalid_response request_id=%s stage=%s where=%s', request_id(), stage, where[:200])
            raise ServiceError('AI_INVALID_RESPONSE', 502, 'وصلت نتيجة تحليل غير مكتملة. حاول مجددًا.', True) from None
    raise ServiceError('AI_UPSTREAM_ERROR', 502, 'تعذّر إكمال الطلب لدى خدمة التحليل.', True)
