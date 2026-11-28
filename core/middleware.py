import logging

from django.db import InterfaceError, OperationalError, ProgrammingError
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)

RETRY_AFTER_SECONDS = 5
# Postgres codes for "table/column does not exist": right after a deploy,
# before migrations finish.
SCHEMA_NOT_READY_CODES = {'42P01', '42703'}

try:  # Redis errors (cache / allauth rate limiting) when Redis is not up yet
    from redis.exceptions import ConnectionError as RedisConnectionError
    from redis.exceptions import TimeoutError as RedisTimeoutError
    REDIS_ERRORS = (RedisConnectionError, RedisTimeoutError)
except ImportError:  # pragma: no cover
    REDIS_ERRORS = ()


def is_service_waking(exception):
    if isinstance(exception, (OperationalError, InterfaceError) + REDIS_ERRORS):
        return True
    if isinstance(exception, ProgrammingError):
        return getattr(exception.__cause__, 'pgcode', None) in SCHEMA_NOT_READY_CODES
    return False


class ServiceWakeupMiddleware:
    """Show an auto-refreshing "waking up" page instead of a 500 while the
    database (Koyeb scales it to zero) or Redis is still starting."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not is_service_waking(exception):
            return None
        logger.warning('Backing service unavailable, serving wake-up page: %r', exception)
        if request.headers.get('HX-Request') or 'application/json' in request.headers.get('Accept', ''):
            response = JsonResponse({'status': 'waking'}, status=503)
        else:
            # Rendered without the request: context processors would hit the DB again.
            response = HttpResponse(render_to_string('waking.html'), status=503)
        response['Retry-After'] = str(RETRY_AFTER_SECONDS)
        response['Cache-Control'] = 'no-store'
        return response
