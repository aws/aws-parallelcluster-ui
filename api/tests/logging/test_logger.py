import json
from unittest.mock import MagicMock

from flask import Response, request as flask_request

from api.logging import RequestResponseLogging, log_request_body_and_headers, log_response_body_and_headers
from api.logging.http_info import REDACTED_VALUE, redact_sensitive_values
from api.logging.logger import DefaultLogger
import logging


def test_logger_level_prod():
  """
  Given a DefaultLogger
    When not running local
      It should set log level to INFO
  """

  logger = DefaultLogger(is_running_local=False)
  assert logger.logger.getEffectiveLevel() == logging.INFO


def test_logger_level_dev():
  """
  Given a DefaultLogger
    When is running local
      It should set log level to DEBUG
  """

  logger = DefaultLogger(is_running_local=True)
  assert logger.logger.getEffectiveLevel() == logging.DEBUG


def test_request_response_logging_extension(app):
    """
    Given a Flask app
      when using the RequestResponseLogging extension
        it should present a log_request before func and a log_response after_func
    """
    RequestResponseLogging(app)

    before_func_names = __get_function_name_list(app.before_request_funcs)
    after_func_names = __get_function_name_list(app.after_request_funcs)

    assert 'log_request' in before_func_names
    assert 'log_response' in after_func_names

def test_request_response_logging_execution_urls_deny_list(app, mocker):
    """
        Given a Flask app
          when using the RequestResponseLogging extension
          when invoking a path from the specified no_logs_path
            it should not call the log_request_body_and_headers and log_response_body_and_headers functions
        """

    mock_log_request = mocker.patch('api.logging.http_info.log_request_body_and_headers')
    mock_log_response = mocker.patch('api.logging.http_info.log_response_body_and_headers')

    RequestResponseLogging(app)

    with app.test_request_context('/logs'):
        app.preprocess_request()
        app.process_response(Response('fake-response'))

    mock_log_request.assert_not_called()
    mock_log_response.assert_not_called()

def test_request_response_logging_execution(app, mocker):
    """
        Given a Flask app
          when using the RequestResponseLogging extension
          when invoking a path
            it should call the log_request_body_and_headers and log_response_body_and_headers functions
        """
    mock_log_request = mocker.patch('api.logging.log_request_body_and_headers')
    mock_log_response = mocker.patch('api.logging.log_response_body_and_headers')

    RequestResponseLogging(app)

    with app.test_request_context('/'):
        app.preprocess_request()
        app.process_response(Response('fake-response'))

    mock_log_request.assert_called_once()
    mock_log_response.assert_called_once()

def __get_function_name_list(functions):
    return list(fun.__name__ for app_name, funcs in functions.items() for fun in funcs)


class MockRequest:
    headers = {'int_value': 100}
    args = {'region': 'eu-west-1'}
    json = {'username': 'user@email.com'}
    path = '/fake-path'
    environ = {
        'serverless.event': {
            'requestContext': {
                'requestId': 'apigw-request-id'
            }
        }
    }


def test_log_request_body_and_headers():
    mock_logger = MagicMock(wraps=DefaultLogger(True))
    log_request_body_and_headers(mock_logger, MockRequest())

    expected_details = {
        'headers': {'int_value': 100},
        'body': {'username': 'user@email.com'},
        'path': '/fake-path',
        'params': {'region': 'eu-west-1'},
        'apigw-request-id': 'apigw-request-id'
    }

    mock_logger.info.assert_called_once_with(expected_details)


def test_log_response_body_and_headers():
    mock_logger = MagicMock(wraps=DefaultLogger(True))
    log_response_body_and_headers(mock_logger, MockRequest())

    expected_details = {
        'headers': {'int_value': 100},
        'body': {'username': 'user@email.com'}
    }

    mock_logger.info.assert_called_once_with(expected_details)


class MockRequestWithSensitiveHeaders:
    headers = {
        'Content-Type': 'application/json',
        'Cookie': 'accessToken=eyJsecrettoken',
        'Set-Cookie': 'accessToken=eyJsecrettoken; Secure; HttpOnly',
        'X-CSRF-Token': 'csrf-secret-value',
        'Authorization': 'Bearer eyJsecrettoken',
    }
    args = {}
    json = None
    path = '/fake-path'
    environ = {}


def test_log_filters_sensitive_headers():
    """
    Given headers containing sensitive values (Cookie, Set-Cookie, X-CSRF-Token, Authorization)
      When logging request body and headers
        Then sensitive headers should be stripped from the log output
    """
    mock_logger = MagicMock(wraps=DefaultLogger(True))
    log_request_body_and_headers(mock_logger, MockRequestWithSensitiveHeaders())

    logged_details = mock_logger.info.call_args[0][0]
    logged_headers = logged_details['headers']

    assert 'Content-Type' in logged_headers
    assert 'Cookie' not in logged_headers
    assert 'Set-Cookie' not in logged_headers
    assert 'X-CSRF-Token' not in logged_headers
    assert 'Authorization' not in logged_headers


class MockRequestWithMixedCaseHeaders:
    headers = {
        'Content-Type': 'application/json',
        'cookie': 'accessToken=eyJsecrettoken',
        'SET-COOKIE': 'accessToken=eyJsecrettoken; Secure; HttpOnly',
        'x-csrf-token': 'csrf-secret-value',
        'AUTHORIZATION': 'Bearer eyJsecrettoken',
    }
    args = {}
    json = None
    path = '/fake-path'
    environ = {}


def test_log_filters_sensitive_headers_case_insensitive():
    mock_logger = MagicMock(wraps=DefaultLogger(True))
    log_request_body_and_headers(mock_logger, MockRequestWithMixedCaseHeaders())

    logged_details = mock_logger.info.call_args[0][0]
    logged_headers = logged_details['headers']

    assert 'Content-Type' in logged_headers
    assert 'cookie' not in logged_headers
    assert 'SET-COOKIE' not in logged_headers
    assert 'x-csrf-token' not in logged_headers
    assert 'AUTHORIZATION' not in logged_headers


DCV_TOKEN = 'a' * 256


def test_log_response_redacts_dcv_session_token():
    """
    Given the JSON response of /manager/get_dcv_session
      When logging response body and headers
        Then the session token is redacted, the rest of the body is kept
        And the response returned to the client still contains the token
    """
    mock_logger = MagicMock(wraps=DefaultLogger(True))
    response = Response(
        json.dumps({'port': '8443', 'session_id': 'KJ1HBPA2yzRkwBdrF9Zt', 'session_token': DCV_TOKEN}),
        mimetype='application/json',
    )

    log_response_body_and_headers(mock_logger, response)

    logged_body = mock_logger.info.call_args[0][0]['body']
    assert logged_body == {'port': '8443', 'session_id': 'KJ1HBPA2yzRkwBdrF9Zt', 'session_token': REDACTED_VALUE}
    assert DCV_TOKEN not in str(mock_logger.info.call_args)
    assert response.json['session_token'] == DCV_TOKEN


def test_redact_sensitive_values_nested_and_key_variants():
    body = {
        'sessionToken': 'secret-1',
        'Session-Token': 'secret-2',
        'nested': {'accessToken': 'secret-3', 'items': [{'password': 'secret-4', 'name': 'keep-me'}]},
        'clientSecret': 'secret-5',
        'nextToken': 'pagination-cursor',
        'clusterName': 'my-cluster',
    }

    redacted = redact_sensitive_values(body)

    assert redacted == {
        'sessionToken': REDACTED_VALUE,
        'Session-Token': REDACTED_VALUE,
        'nested': {'accessToken': REDACTED_VALUE, 'items': [{'password': REDACTED_VALUE, 'name': 'keep-me'}]},
        'clientSecret': REDACTED_VALUE,
        'nextToken': 'pagination-cursor',
        'clusterName': 'my-cluster',
    }
    assert 'secret-' not in str(redacted)


def test_redact_sensitive_values_does_not_modify_input():
    body = {'session_token': DCV_TOKEN, 'nested': [{'password': 'p'}]}

    redact_sensitive_values(body)

    assert body == {'session_token': DCV_TOKEN, 'nested': [{'password': 'p'}]}


class MockRequestWithSensitiveBody:
    headers = {}
    args = {}
    json = {'Username': 'user@email.com', 'nested': {'refresh_token': 'secret-value'}}
    path = '/fake-path'
    environ = {}


def test_log_request_redacts_sensitive_body_without_modifying_request():
    mock_logger = MagicMock(wraps=DefaultLogger(True))
    request = MockRequestWithSensitiveBody()

    log_request_body_and_headers(mock_logger, request)

    logged_body = mock_logger.info.call_args[0][0]['body']
    assert logged_body == {'Username': 'user@email.com', 'nested': {'refresh_token': REDACTED_VALUE}}
    assert request.json['nested']['refresh_token'] == 'secret-value'


def test_log_request_redacts_sensitive_query_params(app):
    """
    Given a request with credentials in the query string (e.g. the OAuth authorization code on /login)
      When logging request body and headers
        Then those params are redacted and the others are kept, including repeated ones
    """
    mock_logger = MagicMock(wraps=DefaultLogger(True))

    with app.test_request_context('/login?code=oauth-code&region=eu-west-1&nextToken=cursor&id=1&id=2&api_key=k'):
        log_request_body_and_headers(mock_logger, flask_request)

    logged_params = mock_logger.info.call_args[0][0]['params']
    assert logged_params == {
        'code': REDACTED_VALUE,
        'region': 'eu-west-1',
        'nextToken': 'cursor',
        'id': ['1', '2'],
        'api_key': REDACTED_VALUE,
    }
