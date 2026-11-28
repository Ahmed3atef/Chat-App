"""WebSocket consumers. Messages between browser tabs travel through the
Redis channel layer (channels_redis): a consumer publishes to a group named
after the chat room, and every consumer subscribed to that group (in any
process) receives the event and pushes rendered HTML to its browser (htmx ws).
"""
import json
import logging

from asgiref.sync import async_to_sync
from channels.generic.websocket import WebsocketConsumer
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string

from chat.models import ChatGroup, GroupMessage

from .permissions import can_access

logger = logging.getLogger(__name__)

MAX_MESSAGE_LENGTH = 300
ONLINE_STATUS_GROUP = 'global-online-status'


def broadcast_online_status_changed():
    """Tell every connected tab to re-render *its own* online status/chat list."""
    from channels.layers import get_channel_layer
    async_to_sync(get_channel_layer().group_send)(ONLINE_STATUS_GROUP, {'type': 'online_status_changed'})


class ChatroomConsumer(WebsocketConsumer):
    def connect(self):
        self.user = self.scope['user']
        self.chatroom_name = self.scope['url_route']['kwargs']['chatroom_name']
        self.chatroom = ChatGroup.objects.filter(group_name=self.chatroom_name).first()

        # Anonymous users and non-members of private/group chats are refused.
        if self.chatroom is None or not can_access(self.user, self.chatroom):
            self.close(code=4403)
            return

        self.accept()
        async_to_sync(self.channel_layer.group_add)(self.chatroom_name, self.channel_name)

        if not self.chatroom.users_online.filter(pk=self.user.pk).exists():
            self.chatroom.users_online.add(self.user)
            self.update_online_count()
            broadcast_online_status_changed()

    def disconnect(self, close_code):
        if getattr(self, 'chatroom', None) is None or not self.user.is_authenticated:
            return
        async_to_sync(self.channel_layer.group_discard)(self.chatroom_name, self.channel_name)
        if self.chatroom.users_online.filter(pk=self.user.pk).exists():
            self.chatroom.users_online.remove(self.user)
            self.update_online_count()
            broadcast_online_status_changed()

    def receive(self, text_data=None, bytes_data=None):
        try:
            body = (json.loads(text_data or '{}').get('body') or '').strip()
        except (ValueError, AttributeError):
            return
        if not body:
            return
        body = body[:MAX_MESSAGE_LENGTH]

        message = GroupMessage.objects.create(body=body, author=self.user, group=self.chatroom)
        async_to_sync(self.channel_layer.group_send)(
            self.chatroom_name, {'type': 'message_handler', 'message_id': message.id}
        )

    def message_handler(self, event):
        message = GroupMessage.objects.select_related('author__profile').filter(id=event['message_id']).first()
        if message is None:  # deleted in the meantime
            return
        html = render_to_string("chat/partials/chat_message_p.html", {
            'message': message,
            'user': self.user,
            'chat_group': self.chatroom,
        })
        self.send(text_data=html)

    def message_updated(self, event):
        message = GroupMessage.objects.select_related('author__profile').filter(id=event['message_id']).first()
        if message is None:
            return
        # Re-rendered for *this* tab's user (alignment and Edit/Delete links
        # depend on who is looking), swapped in place by id.
        self.send(text_data=render_to_string("chat/chat_message.html", {
            'message': message, 'user': self.user, 'chat_group': self.chatroom, 'oob': True,
        }))

    def message_deleted(self, event):
        self.send(text_data=f'<li id="message-{int(event["message_id"])}" hx-swap-oob="delete"></li>')

    def update_online_count(self):
        online_count = self.chatroom.users_online.count() - 1
        async_to_sync(self.channel_layer.group_send)(
            self.chatroom_name, {'type': 'online_count_handler', 'online_count': online_count}
        )

    def online_count_handler(self, event):
        User = get_user_model()
        author_ids = (self.chatroom.chat_messages.values_list('author_id', flat=True)[:30])
        users = User.objects.filter(id__in=list(author_ids))
        html = render_to_string("chat/partials/online_count.html", {
            'online_count': event['online_count'],
            'chat_group': self.chatroom,
            'users': users,
        })
        self.send(text_data=html)


class OnlineStatusConsumer(WebsocketConsumer):
    """Header widgets: how many people are online, and the user's chat list
    with green dots. Each connection renders the HTML for its *own* user."""

    def connect(self):
        self.user = self.scope['user']
        if not self.user.is_authenticated:
            self.close(code=4401)
            return
        async_to_sync(self.channel_layer.group_add)(ONLINE_STATUS_GROUP, self.channel_name)
        self.accept()
        self.send_status()

    def disconnect(self, close_code):
        if self.user.is_authenticated:
            async_to_sync(self.channel_layer.group_discard)(ONLINE_STATUS_GROUP, self.channel_name)

    def receive(self, text_data=None, bytes_data=None):
        pass  # this socket only pushes updates

    def online_status_changed(self, event):
        self.send_status()

    def send_status(self):
        User = get_user_model()
        online_users = (User.objects.filter(online_in_groups__isnull=False)
                        .exclude(pk=self.user.pk).distinct())

        public_chat = ChatGroup.objects.filter(group_name='public').first()
        public_chat_users = public_chat.users_online.exclude(pk=self.user.pk) if public_chat else []

        # Green dot on "Chats": someone other than me is online in one of my chats.
        others = User.objects.exclude(pk=self.user.pk)
        online_in_chats = bool(public_chat_users) or ChatGroup.objects.filter(
            members=self.user, users_online__in=others).exists()

        html = render_to_string("chat/partials/online_status.html", {
            'online_users': online_users,
            'online_in_chats': online_in_chats,
            'public_chat_users': public_chat_users,
            'user': self.user,
        })
        self.send(text_data=html)
