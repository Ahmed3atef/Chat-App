"""Cloudinary storage for chat attachments.

django-cloudinary-storage's MediaCloudinaryStorage only accepts images, so
uploading a PDF/ZIP/etc. in production failed with a 500. Cloudinary keeps
images and other files under different URL types, so pick the backend by
extension: images keep using image storage (old links keep working) and
everything else uses raw storage.
"""
import os

from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible

IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg')


def is_image_name(name):
    return os.path.splitext(name or '')[1].lower() in IMAGE_EXTENSIONS


@deconstructible
class ChatAttachmentCloudinaryStorage(Storage):
    def __init__(self):
        from cloudinary_storage.storage import MediaCloudinaryStorage, RawMediaCloudinaryStorage
        self.image = MediaCloudinaryStorage()
        self.raw = RawMediaCloudinaryStorage()

    def _pick(self, name):
        return self.image if is_image_name(name) else self.raw

    def _save(self, name, content):
        return self._pick(name)._save(name, content)

    def _open(self, name, mode='rb'):
        return self._pick(name)._open(name, mode)

    def get_available_name(self, name, max_length=None):
        return self._pick(name).get_available_name(name, max_length)

    def generate_filename(self, filename):
        return self._pick(filename).generate_filename(filename)

    def exists(self, name):
        return self._pick(name).exists(name)

    def delete(self, name):
        return self._pick(name).delete(name)

    def size(self, name):
        return self._pick(name).size(name)

    def url(self, name):
        return self._pick(name).url(name)
