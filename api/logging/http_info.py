import re
from typing import Union

from flask import Request, Response


def log_request_body_and_headers(_logger, request: Request):
    details = __get_http_info(request)
    details['path'] = request.path
    if request.args:
        details['params'] = __redact_params(request.args)

    if 'serverless.event' in request.environ:
        env = request.environ.get('serverless.event')
        if 'requestContext' in env and 'requestId' in env.get('requestContext'):
            details['apigw-request-id'] = env.get('requestContext').get('requestId')

    _logger.info(details)


def log_response_body_and_headers(_logger, response: Response):
    details = __get_http_info(response)
    _logger.info(details)


def __get_http_info(r: Union[Request,Response]) -> dict:
    headers = __filter_headers(r.headers)
    details = {'headers': headers}

    try:
        body = r.json
        if body:
            details['body'] = redact_sensitive_values(body)
    except:
        pass

    return details


SENSITIVE_HEADERS = [
    'Cookie',
    'Set-Cookie',
    'X-CSRF-Token',
    'Authorization',
]

REDACTED_VALUE = '***REDACTED***'

# Matched against the key lowercased with non-alphanumeric characters removed,
# so 'session_token', 'sessionToken' and 'Session-Token' are all covered.
_SENSITIVE_KEY_PATTERN = re.compile(r'token|secret|password|passwd|credential|authorization|cookie|apikey|privatekey')

# Keys matching the pattern above that do not carry credentials (pagination cursors).
_NON_SENSITIVE_KEYS = {'nexttoken'}

# Query parameters that carry credentials but have generic names, e.g. the OAuth authorization code on /login.
_SENSITIVE_PARAM_KEYS = {'code'}


def __normalize_key(key) -> str:
    return re.sub(r'[^a-z0-9]', '', str(key).lower())


def __is_sensitive_key(key) -> bool:
    normalized = __normalize_key(key)
    return normalized not in _NON_SENSITIVE_KEYS and bool(_SENSITIVE_KEY_PATTERN.search(normalized))


def redact_sensitive_values(value):
    """
    Return a copy of value where the values of sensitive keys are replaced, at any nesting level.
    The input is never modified, so the data used by request handlers and returned to clients is unaffected.
    """
    if isinstance(value, dict):
        return {k: REDACTED_VALUE if __is_sensitive_key(k) else redact_sensitive_values(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_sensitive_values(item) for item in value]
    return value


def __redact_params(params) -> dict:
    """ utility function to remove sensitive information from request query parameters """
    redacted = {}
    for key in params.keys():
        if __is_sensitive_key(key) or __normalize_key(key) in _SENSITIVE_PARAM_KEYS:
            redacted[key] = REDACTED_VALUE
            continue
        values = params.getlist(key) if hasattr(params, 'getlist') else [params[key]]
        redacted[key] = values[0] if len(values) == 1 else values
    return redacted


def __filter_headers(headers: dict):
    """ utility function to remove sensitive information from request/response headers """
    _headers = dict(headers)
    _lower_to_key = {k.lower(): k for k in _headers}
    for header in SENSITIVE_HEADERS:
        key = _lower_to_key.get(header.lower())
        if key:
            _headers.pop(key)
    return _headers
