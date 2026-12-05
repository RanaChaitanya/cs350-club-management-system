# Club Management System

A Django application for one club's equipment, rentals, members, and managers.
Each club deploys its own copy with its own database, private photo storage,
URL, and accounts. A person in several clubs signs up separately at each
club's URL using an invitation from that club. There is no shared login,
central club registry, or combined view across deployments.

## Start a local instance

Install Docker with Compose, start Docker, and run from this repository:

```sh
docker compose up --build -d
docker compose ps -a
```

For a fresh database, create the first manager once:

```sh
docker compose exec web python manage.py createsuperuser
```

Open <http://localhost:8000/accounts/login/>. Log in as that manager, open
**Manage → Members & Invitations**, and issue an invitation for each member.
Members use **Sign up with an invitation** on the login page. The site does
not email invitation codes; managers share them and the club's URL directly.

Rebuild after source changes with `docker compose up --build -d`. Stop with
`docker compose down`; the named database and photo volumes remain.

## Guides

- [Account workflow, design, and step-by-step verification](documentation/accounts.md)
- [Installation, configuration, storage, and HTTPS deployment](documentation/backend.md)
- [Other project documentation](documentation/README.md)

The local Compose stack serves only this computer at `localhost`. For an
online club instance, follow the backend guide's production HTTPS setup,
including the hostname, secrets, database, and private media configuration.
