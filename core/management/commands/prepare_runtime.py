from django.core.management.base import BaseCommand

from chat.models import ChatGroup


class Command(BaseCommand):
    help = 'Run on every container start: make sure the public chat exists and reset stale online status.'

    def handle(self, *args, **options):
        ChatGroup.objects.get_or_create(group_name='public')
        # Online status lives in the DB but WebSocket connections die with the
        # container; after a restart (or Koyeb scale-to-zero) nobody is online.
        cleared = 0
        for group in ChatGroup.objects.prefetch_related('users_online'):
            if group.users_online.exists():
                cleared += group.users_online.count()
                group.users_online.clear()
        self.stdout.write(f'prepare_runtime: public chat ready, cleared {cleared} stale online entries')
