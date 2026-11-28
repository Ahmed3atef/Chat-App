from django.core.cache import cache
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse
from django.views.decorators.cache import never_cache

from .middleware import REDIS_ERRORS

_migrations_done = False


def migrations_pending():
    global _migrations_done
    if _migrations_done:
        return False
    executor = MigrationExecutor(connection)
    pending = bool(executor.migration_plan(executor.loader.graph.leaf_nodes()))
    _migrations_done = not pending
    return pending


@never_cache
def healthz(request):
    """Liveness for Koyeb's health check: no database or Redis involved."""
    return JsonResponse({'app': 'up'})


@never_cache
def readyz(request):
    """Readiness: database (migrated) and Redis answer. Polled by the waking page."""
    status = {'app': 'up'}
    try:
        cache.set('readyz', '1', 5)
        status['redis'] = 'up'
    except REDIS_ERRORS:
        status['redis'] = 'down'
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        status['db'] = 'pending-migrations' if migrations_pending() else 'up'
    except DatabaseError:
        connection.close()
        status['db'] = 'down'
    ok = status['redis'] == 'up' and status['db'] == 'up'
    return JsonResponse(status, status=200 if ok else 503)
