# Backend and local development

The application uses Django, PostgreSQL, Bootstrap, and HTMX. Docker Compose runs the web service, database, and scheduler. For a club installation, follow the [public HTTPS hosting guide](hosting.md).

## Run locally with Docker Compose

Start Docker Desktop (or a Docker Engine with Compose) and run these commands from the repository root.

```sh
docker compose up --build -d
docker compose ps -a
docker compose exec web python manage.py createsuperuser
```

The first launch builds the Django image and starts PostgreSQL. Once the database accepts connections, `migrate` applies the Django migrations and exits with code `0`. The `web` and `scheduler` services then start from the same Django image. In `docker compose ps -a`, expect `db` to be healthy, `migrate` to show `Exited (0)`, and `web` and `scheduler` to be running.

The database starts empty. Run `createsuperuser` once and enter a user ID, name, and password. In this project, that command creates the first club manager. Open [the local login page](http://localhost:8000/accounts/login/), sign in, and open **Manage**. If your Mac's port 8000 is occupied, set `CLUB_WEB_PORT=8001` when you run `docker compose up --build -d` and open `http://localhost:8001/accounts/login/`.

Compose uses PostgreSQL on its private network and publishes Django on your computer's loopback interface. The Compose defaults are for local development. Django's development server serves CSS and JavaScript. The `postgres_data` volume stores accounts, rentals, and other database records. The `media_data` volume stores private uploads at `MEDIA_ROOT`, where Django can retrieve them through permission-checked views.

## Verify the local stack

```sh
docker compose logs migrate scheduler
docker compose exec web python manage.py shell -c 'from django.db import connection; connection.ensure_connection(); print(connection.vendor)'
curl --fail --silent --show-error --output /dev/null http://localhost:8000/static/css/app.css
```

The migration and scheduler logs should show successful startup, with `rentals.jobs.expire_pickups` registered by the scheduler. The Django shell should print `postgresql`. The CSS request should succeed. Substitute your web port if you changed it.

To verify persistence, write a test marker to the media volume, recreate the containers, and check the marker and the manager account.

```sh
docker compose exec web sh -c 'printf "compose-media-ok\n" > "$MEDIA_ROOT/.compose-smoke-test"'
docker compose down
docker compose up --build -d
docker compose exec web sh -c 'cat "$MEDIA_ROOT/.compose-smoke-test"'
docker compose exec web sh -c 'rm "$MEDIA_ROOT/.compose-smoke-test"'
```

Expect `compose-media-ok` and log in again with the manager account you created before. `docker compose down` removes the containers and retains the named volumes. If you used a different web port, use the same `CLUB_WEB_PORT` value when starting again.

Run the pickup expiry tests and the PostgreSQL approval race test in a temporary container if you want to verify those behaviors as well.

```sh
docker compose run --rm web sh -ec 'python -m pip install --no-cache-dir -r requirements-dev.txt && python -m pytest -q rentals/tests/test_jobs.py rentals/tests/test_concurrency.py'
```

For development outside Docker, Django reads `.env` if present and defaults to SQLite when `DATABASE_URL` is empty. See [`.env.example`](../.env.example) for the supported settings.

## Project layout

| Directory | Responsibility |
| --- | --- |
| `config/` | Django settings and root URL configuration |
| `core/` | Shared models, permission checks, scheduler, and photo handling |
| `accounts/` | Invitations, signup, login, and member roles |
| `notifications/` | Notification inbox |
| `items/` | Equipment registration, lookup, search, and QR labels |
| `rentals/` | Rental requests, approval, handover, and due dates |
| `returns/` | Return requests, check-in, overdue handling, and rental history |
| `templates/` | Shared page layout and interface components |

The Django models live in `core/models/`. Feature apps define their routes, views, templates, and tests. For cross-app changes, start with these shared modules.

- `core/permissions.py` contains the manager access checks. Anonymous visitors are redirected to login. Signed-in members receive HTTP 403 on manager-only routes.
- `core/scheduler.py` documents how to register a periodic job.
- `core/photos.py` validates uploads, coordinates file writes with database transactions, and provides the response helper used by permission-checked photo views.

## Items app

Item registration, lookup, manager status changes, search/filter, and QR labels live in `items/`.

Routes (`items/urls.py`, `app_name = "items"`):

| Name | Path | Method | Who |
|------|------|--------|-----|
| `items:list` | `/items/` | GET | any logged-in user |
| `items:detail` | `/items/<pk>/` | GET | any logged-in user |
| `items:photo` | `/items/photos/<pk>/` | GET | any logged-in user |
| `items:manage` | `/items/manage/` | GET | manager |
| `items:create` | `/items/manage/new/` | GET, POST | manager |
| `items:edit` | `/items/manage/<pk>/edit/` | GET, POST | manager |
| `items:mark_unavailable` | `/items/manage/<pk>/unavailable/` | POST | manager |
| `items:mark_available` | `/items/manage/<pk>/available/` | POST | manager |
| `items:label` | `/items/manage/<pk>/label/` | GET | manager |

Service functions (`items/services.py`; all re-check that the actor is a manager and run in a transaction):

- `register_item(...)` — allocates the next `unique_number` (`PREFIX-NNN`, retried on collisions), creates parts and 1–5 registration photos, and writes the initial `StatusLog`.
- `update_item(...)` — edits metadata/photos at any time; the parts list can only change when `has_active_rental(item)` is false.
- `has_active_rental(item)` — true for rentals in `Approved`, `On Loan`, or `Return Requested`.
- `mark_unavailable(...)` / `mark_available(...)` — the only item status transitions owned by this app (`Available → Unavailable` with a required reason, and back). They lock the item and reject a stale `expected_status`.

Read-only queries live in `items/selectors.py`: `filter_items` (q/type/status + prefetched registration thumbnails), `item_types`, `due_date_for`, and `build_item_history` (managers only, merged item/rental/photo entries, oldest first).

Photo rules:

- Registration photos are private. Never expose a public media URL; serve them only through `items:photo`, which requires login and returns 404 for purged photos and rental photos.
- Removing a registration photo sets `purged_at` (soft purge) instead of deleting the row or file, so item history keeps its reference.
- New photos are written inside `atomic_with_files()`; a failure rolls back the rows and deletes any files already written.

QR labels (`items:label`) generate an inline SVG with `segno` (error level M) encoding only the absolute item detail URL, and print via `window.print()` with the site header and bottom navigation hidden by print CSS.

Run the checks for this app with `ruff check items` and `pytest items`.

## Run the HTTPS stack with Docker Compose

Follow the [club hosting guide](hosting.md) for public deployment and maintenance. To exercise the production configuration on one computer, use `CLUB_DOMAIN=localhost` and add `CLUB_BIND_IP=127.0.0.1` to its separate `.env.production` file. Use the guide's `dc` helper and startup commands. On Docker Desktop, omit `sudo` from the helper.

For a local HTTPS check, copy Caddy's public root certificate and use it with `curl`:

```sh
ca_file=$(mktemp)
dc exec -T caddy cat /data/caddy/pki/authorities/local/root.crt > "$ca_file"
curl -I http://localhost/accounts/login/
curl --cacert "$ca_file" -fsS -o /dev/null -w '%{http_code}\n' https://localhost/accounts/login/
curl --cacert "$ca_file" -fsS -o /dev/null -w '%{http_code}\n' https://localhost/static/css/app.css
rm "$ca_file"
```

Expect an HTTPS redirect and two `200` responses. If Caddy has just started, check its logs for certificate issuance before retrying. On the public server, use your domain and omit `--cacert`. Sign in and verify that an authorized user can see a handover photo and that a signed-out visitor cannot fetch it directly. Back up PostgreSQL and the photo volume together before moving an existing deployment or upgrading it.
