from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Q

from chat.models import ChatGroup, GroupMessage


class Command(BaseCommand):
    help = (
        "Delete every user except the ones you keep. Dry run by default: it only "
        "lists what would be deleted. Add --yes to really delete.\n"
        "Example: prune_users --keep-username admin --keep-email someone@example.com"
    )

    def add_arguments(self, parser):
        parser.add_argument('--keep-username', action='append', default=[], help='Username to keep (repeatable)')
        parser.add_argument('--keep-email', action='append', default=[], help='Email to keep (repeatable)')
        parser.add_argument('--yes', action='store_true', help='Actually delete (otherwise dry run)')

    def handle(self, *args, keep_username, keep_email, yes, **options):
        if not keep_username and not keep_email:
            raise CommandError('Refusing to run without at least one --keep-username or --keep-email')
        User = get_user_model()

        keep_q = Q()
        for name in keep_username:
            keep_q |= Q(username__iexact=name)
        for email in keep_email:
            keep_q |= Q(email__iexact=email) | Q(emailaddress__email__iexact=email)
        kept = User.objects.filter(keep_q).distinct()
        doomed = User.objects.exclude(pk__in=kept.values('pk'))

        found = {u.username.lower() for u in kept} | {u.email.lower() for u in kept}
        missing = [k for k in keep_username + keep_email if k.lower() not in found]
        if missing:
            raise CommandError(f'Not found, nothing deleted: {", ".join(missing)}')

        self.stdout.write(self.style.SUCCESS(f'KEEP ({kept.count()}):'))
        for u in kept:
            self.stdout.write(f'  {u.username} <{u.email}>{" [superuser]" if u.is_superuser else ""}')
        self.stdout.write(self.style.WARNING(f'DELETE ({doomed.count()}), with their profiles and chats:'))
        for u in doomed.order_by('date_joined'):
            self.stdout.write(f'  {u.username} <{u.email}>')

        # Their chats: private chats they are in, group chats they created
        # (with everyone's messages in them), and their messages everywhere else.
        doomed_ids = list(doomed.values_list('pk', flat=True))
        rooms = ChatGroup.objects.exclude(group_name='public').filter(
            Q(is_private=True, members__in=doomed_ids) | Q(admin_id__in=doomed_ids)).distinct()
        room_ids = list(rooms.values_list('pk', flat=True))
        messages = GroupMessage.objects.filter(Q(author_id__in=doomed_ids) | Q(group_id__in=room_ids))
        self.stdout.write(self.style.WARNING(
            f'DELETE chats: {len(room_ids)} rooms '
            f'({rooms.filter(is_private=True).count()} private, {rooms.filter(is_private=False).count()} group) '
            f'and {messages.count()} messages'))
        for room in rooms.prefetch_related('members'):
            label = room.groupchat_name or 'private: ' + ', '.join(m.username for m in room.members.all())
            self.stdout.write(f'  {label}')

        if not yes:
            self.stdout.write('\nDry run: nothing was deleted. Run again with --yes to delete.')
            return

        with transaction.atomic():
            deleted_messages = messages.count()
            ChatGroup.objects.filter(pk__in=room_ids).delete()  # cascades to their messages
            deleted_users = doomed.count()
            doomed.delete()  # cascades to profiles and remaining messages
            # Rooms left behind: private chats need 2 members, group chats >= 1.
            empty_private = ChatGroup.objects.filter(is_private=True).annotate(
                n=Count('members')).filter(n__lt=2)
            empty_groups = ChatGroup.objects.filter(is_private=False).exclude(group_name='public').annotate(
                n=Count('members')).filter(n=0)
            leftover = empty_private.count() + empty_groups.count()
            empty_private.delete()
            empty_groups.delete()
        self.stdout.write(self.style.SUCCESS(
            f'Deleted {deleted_users} users, {len(room_ids) + leftover} chat rooms and {deleted_messages} messages.'))
