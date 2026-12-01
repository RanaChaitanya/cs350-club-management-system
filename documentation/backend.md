### Tech Stack
1.  Django==5.2
2.  python>=3.12
3.  bootstrap 5 for ui
4.  htmx for html templates
### What already has been done
1. Backend skeleton

### What has to be done
- After creating the database and schema:
    - updating the config/settings.py file with the database URL
        This needs to change( for development purposes probably everyone will have to set it themselves, with a docker container ready we should be able to have one setup working for everyone)
        ```python
        DATABASES = {
            'default': {
                    'ENGINE': 'django.db.backends.sqlite3',
                    'NAME': BASE_DIR / 'db.sqlite3',
                }
            }
        ```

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

### Notes for docker setup
-   Install requirements.txt only. Use a Python 3.12+ image.
-   Configuration comes from environment variables listed in .env.example, for example DATABASE_URL=postgres://user:pass@db:5432/club.
-   Web: gunicorn config.wsgi. Scheduler: a second container from the same image running python manage.py scheduler.
-   MEDIA_ROOT holds private photos. Mount it as a volume and never serve it publicly.
-   Static files: python manage.py collectstatic into staticfiles/.
-   Allow request bodies of at least 50 MB (5 photos × 10 MB) in the reverse proxy.
-   Behind an HTTPS proxy set BEHIND_HTTPS_PROXY=True, ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS.