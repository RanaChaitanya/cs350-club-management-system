# Club Management System

A self-hosted equipment lending website for student clubs. Members can find equipment, request a rental, and follow it through pickup and return. Managers issue invitations, maintain inventory, approve requests, and record handovers and check-ins.

Each club runs an independent instance with its own URL, accounts, PostgreSQL database, and private equipment photos. This repository is the project deliverable. The team presented the application locally. A prospective club can use the included production configuration to launch its own public site.

| I want to… | Start here |
| --- | --- |
| Put the site online for club members | [Host a club website over HTTPS](documentation/hosting.md) |
| Try the project on my computer | [Local quick start](#local-quick-start) |
| Learn the roles, workflows, or implementation | [Documentation index](documentation/README.md) |

## Local quick start

1. Install and start [Docker with Compose](https://docs.docker.com/compose/install/). Clone the project and start the local services.

   ```sh
   git clone https://github.com/RanaChaitanya/cs350-club-management-system.git
   cd cs350-club-management-system
   docker compose up --build -d
   docker compose ps -a
   ```

2. Once `db` is healthy, `migrate` has exited with code `0`, and `web` and `scheduler` are running, create the first manager. On an existing instance, sign in with the manager already created.

   ```sh
   docker compose exec web python manage.py createsuperuser
   ```

3. Open the [local login page](http://localhost:8000/accounts/login/). Sign in, open **Manage → Members & Invitations**, and issue a code. Share it directly with the member. To try both roles on one computer, open a private browser window and choose **Sign up with an invitation**.

To stop the demo, run `docker compose down`. To resume it, run `docker compose up -d`. To load source changes, run `docker compose up --build -d`. The database and uploaded photos persist in Docker volumes.

The local site is reachable on the host computer. For teammates on other devices, including phones scanning item QR labels, use the club's public hostname from the [hosting guide](documentation/hosting.md).
