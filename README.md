# Club Equipment Management System

A self-hosted Django application for a single club to manage equipment, rentals,
returns, members, and invitations.

Each club deploys its own independent copy: its own server, database, photo
storage, and URL. There is no central server, no shared data, and no club
identifier in the database. Accounts, invitations, and rentals exist only in the
instance where they were created.

## Requirements

- Docker Engine with Docker Compose (recommended), or
- Python 3.12+ and PostgreSQL 15+ for a manual deployment
- A domain name and a server with inbound TCP ports `80` and `443` for HTTPS

## Quick start (local)

```sh
docker compose up --build -d
docker compose ps -a
```

Open <http://localhost:8000/setup/> and create the club:

1. Enter the **club name**.
2. Create the first manager account (user ID, name, contact, password).
3. Submit. You are signed in as the club manager and the club name appears in
   the header, browser title, and Manage page.

The `/setup/` page is available only until the club is created. After that it
redirects to the login page.

If port `8000` is taken, set `CLUB_WEB_PORT=8001` and open
<http://localhost:8001/setup/>.

## First manager and members

- **First manager:** created through the first-run `/setup/` page. The person
  who completes it becomes a manager and has full access.
- **Members:** a manager opens `/accounts/members/`, creates an invitation code,
  and shares it. The member opens `/accounts/signup/` in that same instance and
  signs up with the code. Codes are single-use and expire.
- Accounts are local to the instance. A person in two clubs signs up separately
  in each club's instance and uses each club's own URL.

## Production deployment with HTTPS

Create `.env.production` on the deployment machine:

```dotenv
CLUB_DOMAIN=club.example.org
CLUB_PROD_SECRET_KEY=replace-with-generated-secret
CLUB_PROD_DB_PASSWORD=replace-with-generated-password
```

Generate each secret separately:

```sh
openssl rand -hex 32
```

Point the domain's DNS at the server and allow inbound TCP `80` and `443`.
Caddy obtains and renews the TLS certificate automatically.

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

Then open `https://club.example.org/setup/` and create the club and first
manager. The `migrate` service applies migrations and collects static files;
`web` runs Gunicorn behind Caddy, and `scheduler` runs periodic jobs.

For a local HTTPS test, set `CLUB_DOMAIN=localhost` and `CLUB_BIND_IP=127.0.0.1`
in `.env.production`. Caddy issues a local certificate and redirects HTTP to
HTTPS.

## Configuration

Django settings are read from environment variables (see `.env.example`):

| Variable | Purpose |
|----------|---------|
| `SECRET_KEY` | Django secret key. Use a unique random value per deployment. |
| `DEBUG` | `False` in production. |
| `ALLOWED_HOSTS` | Comma-separated hostnames, e.g. `club.example.org`. |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated origins, e.g. `https://club.example.org`. |
| `DATABASE_URL` | PostgreSQL URL, e.g. `postgresql://user:pass@db:5432/club`. Empty uses SQLite for development. |
| `DB_CONN_MAX_AGE` | Database connection lifetime in seconds. |
| `MEDIA_ROOT` | Private photo storage directory. |
| `BEHIND_HTTPS_PROXY` | `True` behind a TLS-terminating proxy. |
| `SECURE_SSL_REDIRECT` | Redirect HTTP requests to HTTPS. |
| `LOG_LEVEL` | Application log level. |

Production Compose variables (`.env.production`):

| Variable | Purpose |
|----------|---------|
| `CLUB_DOMAIN` | Public hostname without `https://`. |
| `CLUB_PROD_SECRET_KEY` | Production Django secret key. |
| `CLUB_PROD_DB_PASSWORD` | PostgreSQL password. |
| `CLUB_BIND_IP` | Optional host IP to bind ports `80`/`443` (default all). |

## Database and photo storage

- PostgreSQL data lives in the `postgres_data` volume.
- Uploaded photos live in the `media_data` volume at `MEDIA_ROOT`. They are
  private and served only through permission-checked Django views. Never expose
  `/media/` from the reverse proxy.
- Back up the database and photo volume together:

```sh
dc exec db pg_dump -U club club > club-backup.sql
docker run --rm -v club-production_media_data:/media -v "$PWD":/backup \
  alpine tar czf /backup/club-media.tar.gz -C /media .
```

Use the same Compose project name on later deployments so the database and photo
volumes are reused.

## Upgrades

Pull the new source, then rebuild and restart:

```sh
dc up --build -d
```

The `migrate` service applies any new migrations before `web` and `scheduler`
start.

## Verification

```sh
docker compose run --rm web sh -ec \
  'python -m pip install --no-cache-dir -r requirements-dev.txt && python -m pytest -q'
```

Static checks:

```sh
ruff check .
```

## Multiple clubs

Deploy one independent copy per club, each with its own URL, database, photo
storage, and accounts. There is no multi-tenant mode, no club switcher, and no
combined view across clubs. This is intentional.
