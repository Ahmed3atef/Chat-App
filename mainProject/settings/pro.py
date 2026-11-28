from .common import *
import os
import re

import dj_database_url

DEBUG = os.environ.get('DEBUG', 'False') == 'True'

SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    raise RuntimeError('SECRET_KEY environment variable is required in production')

# Cloudinary configuration
CLOUDINARY_STORAGE = {
    'CLOUD_NAME': os.environ.get('CLOUDINARY_CLOUD_NAME'),
    'API_KEY': os.environ.get('CLOUDINARY_API_KEY'),
    'API_SECRET': os.environ.get('CLOUDINARY_API_SECRET'),
}

STORAGES = {
    "default": {
        "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

DEFAULT_FILE_STORAGE = 'cloudinary_storage.storage.MediaCloudinaryStorage'
STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.StaticFilesStorage'


ALLOWED_HOSTS = ["localhost", "127.0.0.1", ".koyeb.app"]

# Automatically add Koyeb's public domain if present
koyeb_domain = os.environ.get("KOYEB_PUBLIC_DOMAIN")
if koyeb_domain:
    ALLOWED_HOSTS.append(koyeb_domain)

# Pull any extra hosts from the custom ALLOWED_HOSTS variable
env_hosts = os.environ.get("ALLOWED_HOSTS")
if env_hosts:
    ALLOWED_HOSTS.extend(env_hosts.split(","))

CSRF_TRUSTED_ORIGINS = [
    "https://*.koyeb.app",
]

# Security settings
# Koyeb serves the app over HTTPS and forwards plain HTTP to the container,
# telling us the original scheme in X-Forwarded-Proto. Without trusting that
# header, SECURE_SSL_REDIRECT would redirect forever.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
# Set USE_HTTPS=False only to run these settings locally over plain HTTP.
USE_HTTPS = os.environ.get('USE_HTTPS', 'True') == 'True'

CSRF_COOKIE_SECURE = USE_HTTPS
SESSION_COOKIE_SECURE = USE_HTTPS
SECURE_SSL_REDIRECT = USE_HTTPS
# Health checks come from inside Koyeb over plain HTTP.
SECURE_REDIRECT_EXEMPT = [r'^healthz/$']

# Only enable HSTS if we are actually using HTTPS
if USE_HTTPS:
    SECURE_HSTS_SECONDS = 31536000  # 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
else:
    SECURE_HSTS_SECONDS = 0
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False

# Database
# CONN_MAX_AGE=0: under ASGI (daphne) each request runs in its own thread, so
# persistent connections pile up instead of being reused.
# connect_timeout keeps requests short while Koyeb's sleeping database wakes
# up; the "waking up" page is shown meanwhile (see core.middleware).
DB_CONNECT_TIMEOUT = int(os.environ.get('DB_CONNECT_TIMEOUT', '5'))
if os.environ.get('DATABASE_URL'):
    DATABASES = {'default': dj_database_url.parse(
        os.environ['DATABASE_URL'], conn_max_age=0, conn_health_checks=True)}
    DATABASES['default'].setdefault('OPTIONS', {})['connect_timeout'] = DB_CONNECT_TIMEOUT
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME'),
            'USER': os.environ.get('DB_USER'),
            'PASSWORD': os.environ.get('DB_PASSWORD'),
            'HOST': os.environ.get('DB_HOST'),
            'PORT': os.environ.get('DB_PORT', '5432'),
            'CONN_MAX_AGE': 0,
            'CONN_HEALTH_CHECKS': True,
            'OPTIONS': {
                'sslmode': os.environ.get('DB_SSLMODE', 'require'),
                'connect_timeout': DB_CONNECT_TIMEOUT,
            },
        }
    }

# Redis
# By default Redis runs *inside the app container* (started by entrypoint.sh
# next to daphne), so the app needs no external Redis service. Set REDIS_URL
# to use an external Redis instead (e.g. when running several instances).
redis_url = os.environ.get('REDIS_URL') or 'redis://127.0.0.1:6379'
if "redis-cli" in redis_url:
    # Accept a pasted "redis-cli -u redis://..." command.
    match = re.search(r'rediss?://\S+', redis_url)
    if match:
        redis_url = match.group(0)
redis_url = redis_url.rstrip('/')


def redis_db(db):
    """Same server, separate logical database (only for URLs without one)."""
    return f"{redis_url}/{db}" if re.fullmatch(r'rediss?://[^/]+', redis_url) else redis_url


CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": redis_db(1),
        "TIMEOUT": 600,
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "SOCKET_CONNECT_TIMEOUT": 3,
            "SOCKET_TIMEOUT": 3,
        }
    }
}

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [redis_db(0)],
        },
    },
}


# Production email settings
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.environ.get('EMAIL_HOST')
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', 587))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') == 'True'
DEFAULT_FROM_EMAIL = os.environ.get('EMAIL_HOST_USER')

# Configure logging for production
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {
            'format': '[{asctime}] {levelname} {message}',
            'style': '{',
            'datefmt': '%d/%b/%Y %H:%M:%S',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'simple',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': True,
        },
        'chat': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'core': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'users': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
    },
}
