def can_access(user, chat_group):
    """Who may read/write a room: everyone (logged in) for the public chat,
    only members for private and group chats."""
    if not user.is_authenticated:
        return False
    if chat_group.group_name == 'public':
        return True
    return chat_group.members.filter(pk=user.pk).exists()
