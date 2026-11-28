# Django Chat Application

This is a real-time chat application built with Django, Django Channels, and Redis. It supports private and group chats, user authentication, and file sharing.

![chat-app demo](./chat-app.gif)

## Features

-   Real-time private and group messaging
-   User authentication (signup, login)
-   File sharing in chatrooms
-   Creation and management of group chatrooms
-   WebSocket communication for live updates

## Technologies Used

-   **Backend:** Django, Django REST Framework, Django Channels
-   **Real-time:** Redis, Daphne
-   **Authentication:** Djoser, Django Allauth, Simple JWT
-   **Database:** PostgreSQL
-   **Other:** Celery (for background tasks), Whitenoise (for static files), drf-yasg (for API documentation), htmx

## Architecture

```
Browser ──HTTP──► Daphne (ASGI) ──► Django views ──► PostgreSQL (users, rooms, messages)
   │                    │
   └──WebSocket (htmx)──┴──► Channels consumers ◄──► Redis channel layer (pub/sub)
                                                  ◄──► Redis cache (allauth rate limiting)
```

**How a message travels:** the browser sends it over a WebSocket; the room's
consumer saves it to PostgreSQL and publishes an event to the room's group on
the **Redis channel layer**; every consumer subscribed to that group (one per
open tab, in any server process) renders the message as HTML and pushes it to
its browser, where htmx appends it to the chat.

**Redis is used for:**

- the Django Channels layer (`channels_redis`): group pub/sub that fans chat
  messages, online counts and online status out to all connected sockets;
- the Django cache (`django-redis`), including django-allauth's login and
  signup rate limiting.

**Deployment (Koyeb free plan):** the free plan runs one instance, so
`redis-server` runs inside the app container, started by `entrypoint.sh`
before Daphne (memory-capped, no persistence: it only holds cache entries and
in-flight messages). Set `REDIS_URL` to use an external Redis instead, e.g.
when running several instances.

## Setup and Installation

To get this project up and running on your local machine, follow these steps:

1.  **Clone the repository:**

    ```bash
    git clone https://github.com/Ahmed3atef/Chat-App.git
    cd Chat-App
    ```

2.  **Set up Python environment and install dependencies:**
    This project uses `uv` for dependency management.

    ```bash
    uv venv
    uv sync
    ```

3.  **Database Setup:**
    Ensure PostgreSQL and Redis servers are running. You can use Docker for this:

    ```bash
    python manage.py startdockerservers
    ```

    Run database migrations:

    ```bash
    python manage.py migrate
    ```

4.  **Create a Superuser (for admin access):**
    ```bash
    python manage.py createsuperuser
    ```

## Usage

To start the application and its associated services:

1.  **Start Gunicorn server:**
    ```bash
    python manage.py start_gunicorn_server
    ```
2.  **Start Celery worker:**
    ```bash
    python manage.py start_celery_worker
    ```
3.  **Start Celery beat (for scheduled tasks):**
    ```bash
    python manage.py start_celery_beat
    ```
4.  **Access the application:**
    Open your web browser and navigate to `http://localhost:8000`.

## API Documentation

The API documentation can be accessed at `/swagger/` (Swagger UI) or `/redoc/` (ReDoc) after the server is running.
