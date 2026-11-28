from django.db import models
from django.conf import settings
import shortuuid
import os


User = settings.AUTH_USER_MODEL


def new_group_name():
    # A plain function (not the bound method shortuuid.uuid) so migrations can
    # serialize it; the bound method was written as an unbound one that fails.
    return shortuuid.uuid()


def chat_file_storage():
    """Storage for chat attachments: on Cloudinary, images and other files need
    different storage types (see chat/storage.py); locally the default storage."""
    from django.core.files.storage import default_storage
    if settings.STORAGES['default']['BACKEND'].startswith('cloudinary_storage.'):
        from .storage import ChatAttachmentCloudinaryStorage
        return ChatAttachmentCloudinaryStorage()
    return default_storage

class ChatGroup(models.Model):
    group_name = models.CharField(max_length=128, unique=True, default=new_group_name)
    users_online = models.ManyToManyField(User, related_name="online_in_groups", blank=True)
    groupchat_name = models.CharField(max_length=128, null=True, blank=True)
    admin = models.ForeignKey(User, related_name='groupchats', blank=True, null=True, on_delete=models.SET_NULL)
    members = models.ManyToManyField(User, related_name='chat_groups', blank=True)
    is_private = models.BooleanField(default = False)
    def __str__(self):
        return self.group_name
    
    
class GroupMessage(models.Model):
    group = models.ForeignKey(ChatGroup, related_name="chat_messages", on_delete=models.CASCADE)
    author = models.ForeignKey(User, on_delete=models.CASCADE)
    body = models.CharField(max_length=300, blank=True, null=True)
    file = models.FileField(upload_to='files/', storage=chat_file_storage, max_length=255, blank=True, null=True)
    created = models.DateTimeField(auto_now_add=True)
    edited = models.DateTimeField(null=True, blank=True)
    
    @property
    def filename(self):
        if self.file:
            return os.path.basename(self.file.name)
        else:
            return None

    def __str__(self):
        if self.body:
            return f'{self.author.username} : {self.body}'
        elif self.file:
            return f'{self.author.username} : {self.filename}'
        return f'{self.author.username} : (empty)'

    class Meta:
        ordering = ['-created']

    @property
    def is_image(self):
        # Decide by file name. Opening the file (as before) downloaded every
        # attachment from Cloudinary on each page render.
        from .storage import is_image_name
        # On Cloudinary, images saved by the old storage have no extension.
        legacy = settings.STORAGES['default']['BACKEND'].startswith('cloudinary_storage.')
        return bool(self.file) and is_image_name(self.file.name, legacy_extensionless=legacy)
