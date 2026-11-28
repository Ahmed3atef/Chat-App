import json

import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from chat.models import ChatGroup, GroupMessage
from mainProject.asgi import application

User = get_user_model()


@pytest.fixture(autouse=True)
def clear_cache():
    # Tests use a real Redis; allauth's rate limits live in the cache and
    # would otherwise carry over between tests and runs.
    from django.core.cache import cache
    cache.clear()


@pytest.fixture
def alice(db):
    return User.objects.create_user('alice', 'alice@example.com', 'pass-12345!')


@pytest.fixture
def bob(db):
    return User.objects.create_user('bob', 'bob@example.com', 'pass-12345!')


@pytest.fixture
def mallory(db):
    return User.objects.create_user('mallory', 'mallory@example.com', 'pass-12345!')


def login(client, user):
    client.force_login(user)
    return client


def test_home_creates_public_chat(client, alice):
    ChatGroup.objects.filter(group_name='public').delete()
    resp = login(client, alice).get(reverse('home'))
    assert resp.status_code == 200
    assert ChatGroup.objects.filter(group_name='public').exists()


def test_login_with_email_works(client, alice):
    from allauth.account.models import EmailAddress
    EmailAddress.objects.create(user=alice, email=alice.email, primary=True, verified=True)
    resp = client.post(reverse('account_login'), {'login': 'alice@example.com', 'password': 'pass-12345!'})
    assert resp.status_code == 302
    assert client.get(reverse('home')).status_code == 200


def test_signup_survives_broken_email(client, settings, monkeypatch, db, dns):
    def boom(*args, **kwargs):
        raise ConnectionRefusedError('smtp down')
    monkeypatch.setattr('django.core.mail.message.EmailMessage.send', boom)
    resp = client.post(reverse('account_signup'), {
        'email': 'new@gmail.com', 'username': 'newbie',
        'password1': 'A-strong-pass-77', 'password2': 'A-strong-pass-77'})
    assert resp.status_code == 302
    assert User.objects.filter(username='newbie').exists()


def test_private_chat_reused_not_duplicated(client, alice, bob, mallory):
    login(client, alice)
    # alice already has a private chat with mallory: must not create extra rooms for bob
    room = ChatGroup.objects.create(is_private=True)
    room.members.add(alice, mallory)
    first = client.get(reverse('start-chat', args=['bob']))
    second = client.get(reverse('start-chat', args=['bob']))
    assert first.url == second.url
    assert ChatGroup.objects.filter(is_private=True).count() == 2
    assert client.get(reverse('start-chat', args=['nobody'])).status_code == 404


def test_private_chat_hidden_from_others(client, alice, bob, mallory):
    room = ChatGroup.objects.create(is_private=True)
    room.members.add(alice, bob)
    assert login(client, mallory).get(reverse('chatroom', args=[room.group_name])).status_code == 404


def test_only_admin_can_delete_or_edit(client, alice, mallory):
    group = ChatGroup.objects.create(groupchat_name='Club', admin=alice)
    group.members.add(alice, mallory)
    login(client, mallory)
    assert client.post(reverse('chatroom-delete', args=[group.group_name])).status_code == 404
    assert client.post(reverse('edit-chatroom', args=[group.group_name]),
                       {'groupchat_name': 'Hacked'}).status_code == 404
    group.refresh_from_db()
    assert group.groupchat_name == 'Club'
    login(client, alice)
    assert client.post(reverse('chatroom-delete', args=[group.group_name])).status_code == 302
    assert not ChatGroup.objects.filter(pk=group.pk).exists()


def test_upload_requires_membership_and_size(client, settings, alice, bob, mallory):
    room = ChatGroup.objects.create(is_private=True)
    room.members.add(alice, bob)
    url = reverse('chat-file-upload', args=[room.group_name])
    f = lambda: SimpleUploadedFile('notes.pdf', b'%PDF-1.4 test', content_type='application/pdf')  # noqa: E731
    assert login(client, mallory).post(url, {'file': f()}, HTTP_HX_REQUEST='true').status_code == 404
    assert login(client, alice).post(url, {'file': f()}, HTTP_HX_REQUEST='true').status_code == 200
    msg = GroupMessage.objects.get(group=room)
    assert msg.filename.startswith('notes') and not msg.is_image
    settings.CHAT_MAX_UPLOAD_MB = 0
    assert client.post(url, {'file': f()}, HTTP_HX_REQUEST='true').status_code == 400


def test_health_endpoints(client, db):
    assert client.get('/healthz/').json() == {'app': 'up'}
    assert client.get('/readyz/').json()['redis'] == 'up'


# ---------- WebSockets (through the real Redis channel layer) ----------

def session_headers(client, user):
    client.force_login(user)
    cookie = client.cookies['sessionid'].value
    return [(b'cookie', f'sessionid={cookie}'.encode()), (b'origin', b'http://localhost')]


@pytest.mark.django_db(transaction=True)
def test_websocket_message_reaches_other_member(client, alice, bob):
    room = ChatGroup.objects.create(is_private=True)
    room.members.add(alice, bob)
    a_headers = session_headers(client, alice)
    b_headers = session_headers(client.__class__(), bob)

    async def scenario():
        path = f'/ws/chatroom/{room.group_name}'
        a = WebsocketCommunicator(application, path, headers=a_headers)
        b = WebsocketCommunicator(application, path, headers=b_headers)
        assert (await a.connect())[0] and (await b.connect())[0]
        # drain online-count updates
        while not await a.receive_nothing(timeout=0.3):
            await a.receive_from()
        while not await b.receive_nothing(timeout=0.3):
            await b.receive_from()
        await a.send_to(text_data=json.dumps({'body': '  hello bob  '}))
        html = await b.receive_from(timeout=3)
        await a.disconnect()
        await b.disconnect()
        return html

    html = async_to_sync(scenario)()
    assert 'hello bob' in html
    assert GroupMessage.objects.get(group=room).body == 'hello bob'


@pytest.mark.django_db(transaction=True)
def test_websocket_rejects_outsiders_and_anonymous(client, alice, bob, mallory):
    room = ChatGroup.objects.create(is_private=True)
    room.members.add(alice, bob)
    m_headers = session_headers(client, mallory)

    async def scenario():
        path = f'/ws/chatroom/{room.group_name}'
        outsider = WebsocketCommunicator(application, path, headers=m_headers)
        anon = WebsocketCommunicator(application, path, headers=[(b'origin', b'http://localhost')])
        evil_origin = WebsocketCommunicator(application, path, headers=[(b'origin', b'https://evil.example')])
        return [(await c.connect())[0] for c in (outsider, anon, evil_origin)]

    assert async_to_sync(scenario)() == [False, False, False]


@pytest.mark.django_db(transaction=True)
def test_online_status_is_rendered_per_user(client, alice, bob, mallory):
    private = ChatGroup.objects.create(is_private=True)
    private.members.add(alice, bob)
    a_headers = session_headers(client, alice)
    m_headers = session_headers(client.__class__(), mallory)

    async def scenario():
        a = WebsocketCommunicator(application, '/ws/online-status/', headers=a_headers)
        m = WebsocketCommunicator(application, '/ws/online-status/', headers=m_headers)
        await a.connect()
        await m.connect()
        a_html = await a.receive_from(timeout=3)
        m_html = await m.receive_from(timeout=3)
        await a.disconnect()
        await m.disconnect()
        return a_html, m_html

    a_html, m_html = async_to_sync(scenario)()
    assert private.group_name in a_html       # alice sees her private chat
    assert private.group_name not in m_html   # mallory must not


# ---------- Cloudinary attachments (upload mocked) ----------

@pytest.fixture
def fake_cloudinary(monkeypatch):
    import cloudinary
    cloudinary.config(cloud_name='demo', api_key='k', api_secret='s', secure=True)
    calls = []

    def upload(file, **options):
        calls.append(options)
        base = f"{options['folder']}/{file.name.rsplit('.', 1)[0]}_abc123"
        if options['resource_type'] == 'image':
            return {'public_id': base, 'format': file.name.rsplit('.', 1)[1].lower()}
        return {'public_id': f"{base}.{file.name.rsplit('.', 1)[1]}"}

    monkeypatch.setattr('cloudinary.uploader.upload', upload)
    return calls


def test_gif_is_stored_and_served_as_gif(fake_cloudinary):
    from django.core.files.base import ContentFile
    from chat.storage import ChatAttachmentCloudinaryStorage, is_image_name
    storage = ChatAttachmentCloudinaryStorage()
    name = storage.save('files/party.gif', ContentFile(b'GIF89a...', name='party.gif'))
    assert fake_cloudinary[-1]['resource_type'] == 'image'
    assert name == 'media/files/party_abc123.gif'
    assert storage.url(name) == 'https://res.cloudinary.com/demo/image/upload/v1/media/files/party_abc123.gif'
    assert is_image_name(name)


def test_other_files_are_raw_and_legacy_images_still_work(fake_cloudinary):
    from django.core.files.base import ContentFile
    from chat.storage import ChatAttachmentCloudinaryStorage, is_image_name
    storage = ChatAttachmentCloudinaryStorage()
    name = storage.save('files/report.pdf', ContentFile(b'%PDF', name='report.pdf'))
    assert fake_cloudinary[-1]['resource_type'] == 'raw'
    assert storage.url(name) == 'https://res.cloudinary.com/demo/raw/upload/v1/media/files/report_abc123.pdf'
    legacy = 'media/files/image_2026-01-02_012018997_kvhahe'   # saved by the old storage
    assert storage.url(legacy) == 'https://res.cloudinary.com/demo/image/upload/v1/' + legacy
    assert is_image_name(legacy, legacy_extensionless=True) and not is_image_name('notes.pdf', True)


# ---------- Editing and deleting messages ----------

def test_only_author_can_edit_or_delete(client, alice, bob):
    pub, _ = ChatGroup.objects.get_or_create(group_name='public')
    msg = GroupMessage.objects.create(group=pub, author=alice, body='original')
    login(client, bob)
    assert client.post(reverse('message-edit', args=[msg.id]), {'body': 'hacked'}).status_code == 404
    assert client.post(reverse('message-delete', args=[msg.id])).status_code == 404
    login(client, alice)
    assert client.get(reverse('message-edit', args=[msg.id])).status_code == 200
    assert client.post(reverse('message-edit', args=[msg.id]), {'body': '   '}).status_code == 400
    assert client.post(reverse('message-edit', args=[msg.id]), {'body': 'fixed typo'}).status_code == 204
    msg.refresh_from_db()
    assert msg.body == 'fixed typo' and msg.edited is not None
    assert client.get(reverse('message-edit', args=[msg.id])).status_code == 200
    assert client.post(reverse('message-delete', args=[msg.id])).status_code == 204
    assert not GroupMessage.objects.filter(pk=msg.id).exists()


@pytest.mark.django_db(transaction=True)
def test_edit_and_delete_reach_other_tabs(client, alice, bob):
    pub, _ = ChatGroup.objects.get_or_create(group_name='public')
    msg = GroupMessage.objects.create(group=pub, author=alice, body='hello')
    b_headers = session_headers(client.__class__(), bob)
    login(client, alice)

    async def scenario():
        from asgiref.sync import sync_to_async
        b = WebsocketCommunicator(application, '/ws/chatroom/public', headers=b_headers)
        await b.connect()
        while not await b.receive_nothing(timeout=0.3):
            await b.receive_from()
        await sync_to_async(client.post)(reverse('message-edit', args=[msg.id]), {'body': 'hello, edited'})
        edited = await b.receive_from(timeout=3)
        await sync_to_async(client.post)(reverse('message-delete', args=[msg.id]))
        deleted = await b.receive_from(timeout=3)
        await b.disconnect()
        return edited, deleted

    edited, deleted = async_to_sync(scenario)()
    assert f'id="message-{msg.id}"' in edited and 'hello, edited' in edited and 'hx-swap-oob="outerHTML"' in edited
    assert '/edit/' not in edited and '/delete/' not in edited  # bob is not the author
    assert deleted == f'<li id="message-{msg.id}" hx-swap-oob="delete"></li>'


# ---------- Signup: email must be real and confirmed, password strong ----------

@pytest.fixture
def dns(monkeypatch):
    """Fake DNS: domains listed in `bad` can't receive mail, others can."""
    bad = {'nope-not-a-domain.example', 'example.com'}
    monkeypatch.setattr('core.email_validation.domain_accepts_mail', lambda d: d not in bad)
    return bad


def signup(client, email, password='A-strong-pass-77', username='newbie'):
    return client.post(reverse('account_signup'), {
        'email': email, 'username': username, 'password1': password, 'password2': password})


INVALID_PASSWORDS = {
    'too short': 'Ab1!x',
    'too common': 'password',
    'only numbers': '84736251908',
    'same as username': 'weakuser1',
    'empty': '',
}


@pytest.mark.parametrize('reason', INVALID_PASSWORDS)
def test_signup_form_never_saves_invalid_password(client, db, dns, reason):
    resp = signup(client, 'weak@gmail.com', password=INVALID_PASSWORDS[reason], username='weakuser1')
    assert resp.status_code == 200, reason  # form shown again with an error
    assert not User.objects.filter(username='weakuser1').exists(), reason


def test_signup_form_never_saves_mismatched_passwords(client, db, dns):
    resp = client.post(reverse('account_signup'), {
        'email': 'mm@gmail.com', 'username': 'mismatch',
        'password1': 'A-strong-pass-77', 'password2': 'A-strong-pass-78'})
    assert resp.status_code == 200 and not User.objects.filter(username='mismatch').exists()


@pytest.mark.parametrize('reason', INVALID_PASSWORDS)
def test_api_signup_never_saves_invalid_password(client, db, dns, reason):
    resp = client.post('/auth/users/', {'username': 'weakuser1', 'email': 'weak@gmail.com',
                                        'password': INVALID_PASSWORDS[reason]})
    assert resp.status_code == 400, reason
    assert not User.objects.filter(username='weakuser1').exists(), reason


def test_signup_rejects_domain_without_mail(client, db, dns):
    for email in ('x@nope-not-a-domain.example', 'x@example.com'):
        resp = signup(client, email)
        assert resp.status_code == 200, email
        assert not User.objects.filter(email=email).exists()


def test_unverified_account_cannot_log_in_until_confirmed(client, db, dns, mailoutbox):
    resp = signup(client, 'gg@gg.com')
    assert resp.status_code == 302 and 'confirm-email' in resp.url
    assert client.get(reverse('home')).status_code == 302  # not logged in

    resp = client.post(reverse('account_login'), {'login': 'gg@gg.com', 'password': 'A-strong-pass-77'})
    assert 'confirm-email' in resp.url  # login refused until the email is confirmed

    link = next(line for msg in mailoutbox for line in msg.body.splitlines() if '/confirm-email/' in line)
    client.get(link[link.index('/accounts/'):].strip())
    assert client.get(reverse('home')).status_code == 200  # confirmed and logged in


def test_api_signup_works_and_checks_email(client, db, dns):
    url = '/auth/users/'
    bad = client.post(url, {'username': 'api1', 'email': 'a@example.com', 'password': 'A-strong-pass-77'})
    assert bad.status_code == 400 and 'email' in bad.json()
    ok = client.post(url, {'username': 'api2', 'email': 'API2@Gmail.com', 'password': 'A-strong-pass-77'})
    assert ok.status_code == 201, ok.content
    assert User.objects.get(username='api2').email == 'api2@gmail.com'
