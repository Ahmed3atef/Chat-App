"""Cloudinary storage for chat attachments (images, GIFs and any other file).

Cloudinary keeps images and other files apart ("image" vs "raw" resource
types, with different URLs), and django-cloudinary-storage's
MediaCloudinaryStorage handles images only, returning names *without* an
extension. So:

* image files (jpg, png, gif, webp, ...) are uploaded as Cloudinary images and
  stored as "<public_id>.<format>", e.g. "media/files/party_x1y2.gif"; their
  URL asks for exactly that format, so animated GIFs play as GIFs;
* every other file is uploaded as "raw" (the public id keeps its extension);
* names with no extension are images saved by the old storage; they keep
  working as images.
"""
import os

import cloudinary
import cloudinary.uploader
import cloudinary.utils
import requests
from django.core.files.storage import Storage
from django.core.files.uploadedfile import UploadedFile
from django.utils.deconstruct import deconstructible

IMAGE_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'svg', 'avif', 'heic', 'tif', 'tiff', 'ico'}


def _ext(name):
    return os.path.splitext(name or '')[1].lstrip('.').lower()


def is_image_name(name, legacy_extensionless=False):
    """True for image files. With legacy_extensionless, a name without an
    extension also counts (images stored by the old Cloudinary storage)."""
    ext = _ext(name)
    return ext in IMAGE_EXTENSIONS or (legacy_extensionless and bool(name) and ext == '')


def resource_type_for(name):
    return 'image' if is_image_name(name, legacy_extensionless=True) else 'raw'


@deconstructible
class ChatAttachmentCloudinaryStorage(Storage):
    TAG = 'chat-attachment'

    def __init__(self, prefix='media'):
        self.prefix = prefix.strip('/')

    # --- naming --------------------------------------------------------
    def _with_prefix(self, name):
        name = name.replace('\\', '/')
        if self.prefix and not name.startswith(self.prefix + '/'):
            name = f'{self.prefix}/{name}'
        return name

    def _public_id(self, name):
        """Cloudinary public id: images without extension, raw files with it."""
        name = self._with_prefix(name)
        if resource_type_for(name) == 'image' and _ext(name):
            return os.path.splitext(name)[0]
        return name

    # --- Storage API ---------------------------------------------------
    def _save(self, name, content):
        name = self._with_prefix(name)
        resource_type = resource_type_for(name)
        options = {
            'use_filename': True,
            'unique_filename': True,
            'resource_type': resource_type,
            'tags': self.TAG,
        }
        folder = os.path.dirname(name)
        if folder:
            options['folder'] = folder
        response = cloudinary.uploader.upload(UploadedFile(content, os.path.basename(name)), **options)
        if resource_type == 'image':
            # Keep the real format (e.g. ".gif") so URLs and type checks work.
            return f"{response['public_id']}.{response.get('format') or _ext(name)}"
        return response['public_id']

    def _open(self, name, mode='rb'):
        from django.core.files.base import ContentFile
        response = requests.get(self.url(name), timeout=30)
        if response.status_code == 404:
            raise FileNotFoundError(name)
        response.raise_for_status()
        file = ContentFile(response.content)
        file.name = name
        return file

    def url(self, name):
        name = self._with_prefix(name)
        resource_type = resource_type_for(name)
        options = {'resource_type': resource_type, 'secure': True}
        ext = _ext(name)
        if resource_type == 'image' and ext:
            options['format'] = ext  # deliver exactly this format (animated GIF stays GIF)
        url, _ = cloudinary.utils.cloudinary_url(self._public_id(name), **options)
        return url

    def delete(self, name):
        response = cloudinary.uploader.destroy(
            self._public_id(name), invalidate=True, resource_type=resource_type_for(self._with_prefix(name)))
        return response.get('result') == 'ok'

    def exists(self, name):
        # Uploads always get a unique Cloudinary name; never overwrite.
        return False

    def size(self, name):
        response = requests.head(self.url(name), timeout=15)
        return int(response.headers['content-length']) if response.ok else None

    def get_available_name(self, name, max_length=None):
        return name if max_length is None else name[:max_length]
