from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from .forms import ChatRoomEditForm, ChatmessageCreateForm, NewGroupForm
from .models import ChatGroup, GroupMessage
from .consumers import MAX_MESSAGE_LENGTH
from .permissions import can_access


class ChatView(LoginRequiredMixin, View):
    """Shows a chat room. New messages are sent over the WebSocket
    (see consumers.ChatroomConsumer), not posted to this view."""

    def get(self, request, chatroom_name='public'):
        if chatroom_name == 'public':
            chat_group, _ = ChatGroup.objects.get_or_create(group_name='public')
        else:
            chat_group = get_object_or_404(ChatGroup, group_name=chatroom_name)

        other_user = None
        if chat_group.is_private:
            if not chat_group.members.filter(pk=request.user.pk).exists():
                raise Http404
            other_user = chat_group.members.exclude(pk=request.user.pk).first()

        if chat_group.groupchat_name and not chat_group.members.filter(pk=request.user.pk).exists():
            if request.user.emailaddress_set.filter(verified=True).exists():
                chat_group.members.add(request.user)
            else:
                messages.warning(request, 'You need to verify your email to join the chat!')
                return redirect('profile-settings')

        chat_messages = chat_group.chat_messages.select_related('author__profile')[:30]
        context = {
            "chat_messages": chat_messages,
            "form": ChatmessageCreateForm(),
            "other_user": other_user,
            "chatroom_name": chat_group.group_name,
            "chat_group": chat_group,
        }
        return render(request, 'chat/chat.html', context)


class GetOrCreateChatroom(LoginRequiredMixin, View):
    """Open the private chat between the current user and <username>."""

    def get(self, request, username):
        if request.user.username == username:
            return redirect('home')
        other_user = get_object_or_404(get_user_model(), username=username)

        # A private room whose two members are exactly these two users.
        # Annotate before the member filters: otherwise Count() reuses the
        # filtered join and sees only one member.
        chatroom = (
            ChatGroup.objects.filter(is_private=True)
            .annotate(n_members=Count('members', distinct=True))
            .filter(n_members=2, members=request.user)
            .filter(members=other_user)
            .first()
        )
        if chatroom is None:
            chatroom = ChatGroup.objects.create(is_private=True)
            chatroom.members.add(other_user, request.user)
        return redirect('chatroom', chatroom.group_name)


class CreateGroupChat(LoginRequiredMixin, View):
    def get(self, request):
        return render(request, 'chat/create_groupchat.html', {'form': NewGroupForm()})

    def post(self, request):
        form = NewGroupForm(request.POST)
        if form.is_valid():
            new_groupchat = form.save(commit=False)
            new_groupchat.admin = request.user
            new_groupchat.save()
            new_groupchat.members.add(request.user)
            return redirect('chatroom', new_groupchat.group_name)
        return render(request, 'chat/create_groupchat.html', {'form': form})


class AdminOnlyMixin:
    """Only the group's admin may edit or delete it (GET *and* POST)."""

    def get_admin_group(self, request, chatroom_name):
        chat_group = get_object_or_404(ChatGroup, group_name=chatroom_name)
        if chat_group.admin_id is None or request.user.pk != chat_group.admin_id:
            raise Http404()
        return chat_group


class ChatroomEdit(LoginRequiredMixin, AdminOnlyMixin, View):
    def get(self, request, chatroom_name):
        chat_group = self.get_admin_group(request, chatroom_name)
        form = ChatRoomEditForm(instance=chat_group)
        return render(request, 'chat/chatroom_edit.html', {'form': form, 'chat_group': chat_group})

    def post(self, request, chatroom_name):
        chat_group = self.get_admin_group(request, chatroom_name)
        form = ChatRoomEditForm(request.POST, instance=chat_group)
        if not form.is_valid():
            return render(request, 'chat/chatroom_edit.html', {'form': form, 'chat_group': chat_group})
        form.save()
        remove_ids = [i for i in request.POST.getlist('remove_members') if i.isdigit()]
        # The admin can't remove themselves this way (they'd lose the group).
        to_remove = chat_group.members.filter(pk__in=remove_ids).exclude(pk=request.user.pk)
        chat_group.members.remove(*to_remove)
        return redirect('chatroom', chatroom_name)


class ChatroomDelete(LoginRequiredMixin, AdminOnlyMixin, View):
    def get(self, request, chatroom_name):
        chat_group = self.get_admin_group(request, chatroom_name)
        return render(request, 'chat/chatroom_delete.html', {'chat_group': chat_group})

    def post(self, request, chatroom_name):
        chat_group = self.get_admin_group(request, chatroom_name)
        chat_group.delete()
        messages.success(request, 'Chatroom deleted')
        return redirect('home')


class ChatroomLeave(LoginRequiredMixin, View):
    def get_member_group(self, request, chatroom_name):
        chat_group = get_object_or_404(ChatGroup, group_name=chatroom_name)
        if not chat_group.members.filter(pk=request.user.pk).exists():
            raise Http404()
        return chat_group

    def get(self, request, chatroom_name):
        self.get_member_group(request, chatroom_name)
        return render(request, 'chat/partials/modal_chat_leave.html')

    def post(self, request, chatroom_name):
        chat_group = self.get_member_group(request, chatroom_name)
        chat_group.members.remove(request.user)
        chat_group.users_online.remove(request.user)
        messages.success(request, 'You left the Chat')
        return redirect('home')


class ChatFileUpload(LoginRequiredMixin, View):
    def post(self, request, chatroom_name):
        chat_group = get_object_or_404(ChatGroup, group_name=chatroom_name)
        if not can_access(request.user, chat_group):
            raise Http404()

        upload = request.FILES.get('file')
        if not upload:
            return HttpResponseBadRequest('No file')
        max_bytes = settings.CHAT_MAX_UPLOAD_MB * 1024 * 1024
        if upload.size > max_bytes:
            return HttpResponseBadRequest(f'Files can be at most {settings.CHAT_MAX_UPLOAD_MB} MB')

        message = GroupMessage.objects.create(file=upload, author=request.user, group=chat_group)

        # Every open tab in the room (including the sender's) gets the message
        # through the Redis channel layer.
        async_to_sync(get_channel_layer().group_send)(
            chat_group.group_name, {'type': 'message_handler', 'message_id': message.id}
        )
        return HttpResponse()


def broadcast(group_name, event):
    """Send an event to every open tab in the room (Redis channel layer)."""
    async_to_sync(get_channel_layer().group_send)(group_name, event)


def own_message(request, message_id):
    """The current user's own message, in a room they can still access."""
    message = get_object_or_404(GroupMessage.objects.select_related('group'), pk=message_id)
    if message.author_id != request.user.pk or not can_access(request.user, message.group):
        raise Http404()
    return message


class MessageEdit(LoginRequiredMixin, View):
    """Inline editing of your own text messages (htmx). The new text reaches
    every open tab through the channel layer, including the editor's."""

    def get(self, request, message_id):
        message = own_message(request, message_id)
        if not message.body:
            raise Http404()  # files can only be deleted
        template = 'chat/partials/message_content.html' if request.GET.get('cancel') else 'chat/partials/message_edit_form.html'
        return render(request, template, {'message': message, 'user': request.user})

    def post(self, request, message_id):
        message = own_message(request, message_id)
        if not message.body:
            raise Http404()
        body = (request.POST.get('body') or '').strip()[:MAX_MESSAGE_LENGTH]
        if not body:
            return HttpResponseBadRequest('A message cannot be empty')
        if body != message.body:
            message.body = body
            message.edited = timezone.now()
            message.save(update_fields=['body', 'edited'])
        broadcast(message.group.group_name, {'type': 'message_updated', 'message_id': message.id})
        return HttpResponse(status=204)


class MessageDelete(LoginRequiredMixin, View):
    def post(self, request, message_id):
        message = own_message(request, message_id)
        group_name = message.group.group_name
        message_id = message.id
        message.delete()  # django-cleanup also removes an attached file
        broadcast(group_name, {'type': 'message_deleted', 'message_id': message_id})
        return HttpResponse(status=204)
