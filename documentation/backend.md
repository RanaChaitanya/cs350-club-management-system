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

### Notes for docker setup
-   Install requirements.txt only. Use a Python 3.12+ image.
-   Configuration comes from environment variables listed in .env.example, for example DATABASE_URL=postgres://user:pass@db:5432/club.
-   Web: gunicorn config.wsgi. Scheduler: a second container from the same image running python manage.py scheduler.
-   MEDIA_ROOT holds private photos. Mount it as a volume and never serve it publicly.
-   Static files: python manage.py collectstatic into staticfiles/.
-   Allow request bodies of at least 50 MB (5 photos × 10 MB) in the reverse proxy.
-   Behind an HTTPS proxy set BEHIND_HTTPS_PROXY=True, ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS.