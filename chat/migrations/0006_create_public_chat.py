from django.db import migrations


def create_public_chat(apps, schema_editor):
    # The home page shows the "public" chat; without it every login hits a 404.
    ChatGroup = apps.get_model('chat', 'ChatGroup')
    ChatGroup.objects.get_or_create(group_name='public')


class Migration(migrations.Migration):

    dependencies = [
        ('chat', '0005_groupmessage_file_alter_chatgroup_group_name_and_more'),
    ]

    operations = [
        migrations.RunPython(create_public_chat, migrations.RunPython.noop),
    ]
