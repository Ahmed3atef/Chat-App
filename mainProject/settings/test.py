"""Settings for the test suite: dev settings, with database/Redis hosts from
the environment (so tests can run in Docker or CI)."""
import os

from .dev import *  # noqa: F401,F403

DATABASES['default'].update({  # noqa: F405
    'HOST': os.environ.get('DB_HOST', 'localhost'),
    'NAME': os.environ.get('DB_NAME', 'dummyDatabase'),
    'USER': os.environ.get('DB_USER', 'admin'),
    'PASSWORD': os.environ.get('DB_PASSWORD', 'admin'),
})
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']
