### Tech Stack
1.  Django==5.2
2.  python>=3.12
3.  bootstrap 5 for ui
4.  htmx for html templates
### Run locally with Docker Compose

Start Docker Desktop (or a Docker Engine with Compose) and run these commands from the repository root.

```sh
docker compose up --build -d
docker compose ps -a
docker compose exec web python manage.py createsuperuser
```

The first launch builds the Django image and starts PostgreSQL. Once the database accepts connections, `migrate` applies the Django migrations and exits with code `0`. The `web` and `scheduler` services then start from the same Django image. In `docker compose ps -a`, expect `db` to be healthy, `migrate` to show `Exited (0)`, and `web` and `scheduler` to be running.

The database starts empty. Open [the setup page](http://localhost:8000/setup/) and create the club name and the first manager account. In this project, that first-run page creates the first club manager. Afterwards open [the local login page](http://localhost:8000/accounts/login/), sign in, and open **Manage**. If your Mac's port 8000 is occupied, set `CLUB_WEB_PORT=8001` when you run `docker compose up --build -d` and open `http://localhost:8001/setup/`.

Compose uses PostgreSQL on its private network and publishes Django on your computer's loopback interface. The Compose defaults are for local development. Django's development server serves CSS and JavaScript. The `postgres_data` volume stores accounts, rentals, and other database records. The `media_data` volume stores private uploads at `MEDIA_ROOT`, where Django can retrieve them through permission-checked views.

### Verify the local stack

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

### Backend guide
- User manager status checking helpers and mixins in core/permissions.py. Anonymous users are redirected to the login page, members get 403.
- Scheduler for time based periodic jobs is in core/scheduler.py runs once a minute. How to add a job is in the docstring of the scheduler.py file
- Photo handling helpers in core/photos.py (implemented it to keep consitency as it wasn't assigned to anybody in our split)
    - PhotosField - form for 1 to 5 photos from the gallery or camera min_count=0 makes the photos optional
    - atomic_with_files - wrapper for photo transactions to the database. If client drops out or smth, either all get written and the transaction finished, or it is rolled back and the photos are deleted.
    - private_file_response - sending a photo to the browser, function calling it has to check users permissions first

-   Project layout:

| Path | Owner | Contents |
|------|-------|----------|
| `config/` | shared | settings, root URLs |
| `core/` | shared | all models, permissions, scheduler, photo helpers, base templates |
| `accounts/` | Person A | invitations, sign-up, login, members and roles |
| `notifications/` | Person A | notification inbox |
| `items/` | Person B | item registration and lookup, search, QR labels |
| `rentals/` | Person C | requests, approval, handover, due dates |
| `returns/` | Person D | return requests, check-in, overdue handling, history |
| `templates/` | shared | `base.html` layout |

- Each app has its own urls.py mounted under /<app>/, its own ui templates and tests/ directory
- All data models live in core/models one module per entity. 
- Added a base template with bootstrap imports, we can fill title and content fields(templates/base.html)

### Items app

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

### Hosted deployment notes
-   Install requirements.txt only. Use a Python 3.12+ image.
-   Configuration comes from environment variables listed in .env.example, for example DATABASE_URL=postgres://user:pass@db:5432/club.
-   Web: gunicorn config.wsgi. Scheduler: a second container from the same image running python manage.py scheduler.
-   MEDIA_ROOT holds private photos. Mount it as a volume and never serve it publicly.
-   Static files: python manage.py collectstatic into staticfiles/.
-   Allow request bodies of at least 50 MB (5 photos × 10 MB) in the reverse proxy.
-   Behind an HTTPS proxy set BEHIND_HTTPS_PROXY=True, ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS.

### Run the HTTPS stack with Docker Compose

From the repository root, create `.env.production` on the deployment machine. Set `CLUB_DOMAIN` to the public hostname without `https://`. Generate each secret separately with `openssl rand -hex 32` and replace the placeholders below. The hex database password can be inserted directly into `DATABASE_URL`.

```dotenv
CLUB_DOMAIN=club.example.org
CLUB_PROD_SECRET_KEY=replace-with-generated-secret
CLUB_PROD_DB_PASSWORD=replace-with-generated-password
```

For a local test, use `CLUB_DOMAIN=localhost` and add `CLUB_BIND_IP=127.0.0.1`. Caddy will issue a local certificate and redirect HTTP to HTTPS. For public hosting, point the domain's DNS at the server and allow inbound TCP ports `80` and `443`. Caddy will obtain and renew the public certificate. The host needs both ports available.

```sh
dc() {
  docker compose --env-file .env.production -p club-production \
    -f compose.yaml -f compose.production.yaml "$@"
}
dc config --quiet
dc up --build -d
dc ps -a
dc logs --tail=50 migrate web scheduler caddy
```

Then open `https://$CLUB_DOMAIN/setup/` and create the club name and first manager account. The setup page is available only until the club exists.

Use the same Compose project name on subsequent deployments so the database and photo volumes are reused. The `migrate` service exits with code `0` after applying migrations and collecting static files. Caddy serves the collected files through its read-only volume mount and forwards app requests to Gunicorn. Private photos stay in the web service's media volume, and Django checks access to them. Complete the first-run setup once for a new database.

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
