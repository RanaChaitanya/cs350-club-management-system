# Host a club website over HTTPS

This walkthrough takes a club from an empty Ubuntu Server 24.04 LTS virtual machine to a website that members can use from their phones and laptops. An Azure Ubuntu VM or another Linux VM with a public IP works for this setup. One club needs one server, one hostname it controls, and someone responsible for access, updates, and backups.

## 1. Prepare the server and hostname

1. Create an Ubuntu Server VM with a persistent disk and a stable public IPv4 address. Save the administrator username and configure SSH key access. In Azure, these correspond to the VM, its managed disk, and a static public IP.
2. In the provider's inbound firewall rules, allow TCP **80** and **443** from the internet. Allow TCP **22** from the administrator's IP for SSH. If the host has its own firewall, allow the same traffic there. Keep PostgreSQL and the Django application port internal.
3. At your DNS provider, add an **A** record for your chosen hostname pointing to the VM's public IPv4 address. For example, to use `equipment.example.org` under the `example.org` zone, the record name is usually `equipment`. Only publish an **AAAA** record if IPv6 also reaches this server.
4. On your laptop, run `nslookup equipment.example.org`, substituting your hostname. Confirm the answer contains the server's public IP. Then connect with `ssh YOUR_ADMIN_USER@YOUR_SERVER_IP`. Run the remaining setup commands **on the server** from a Bash shell.

Caddy uses the hostname to obtain and renew a publicly trusted certificate. Leave ports 80 and 443 available to Caddy and keep its data volume across restarts. [How Caddy automatic HTTPS works](https://caddyserver.com/docs/automatic-https)

## 2. Install Docker and clone the project

Install Docker Engine and the Compose plugin using Docker's [Ubuntu installation instructions](https://docs.docker.com/engine/install/ubuntu/#install-using-the-apt-repository). Use the current Compose plugin because the production override uses the `!reset` YAML tag. Verify the installation, then clone the repository.

```bash
sudo docker run --rm hello-world
sudo docker compose version
sudo apt-get update
sudo apt-get install -y git openssl curl
git clone https://github.com/RanaChaitanya/cs350-club-management-system.git
cd cs350-club-management-system
```

## 3. Configure this club

Run this block **once for a new deployment**. At the prompt, enter your real hostname, such as `equipment.yourclub.org`, without a protocol, port, or path. The block generates two independent secrets and writes a private `.env.production` file. It refuses to overwrite an existing file.

```bash
(
  set -eC
  umask 077
  read -rp "Club hostname: " club_domain
  club_secret=$(openssl rand -hex 32)
  club_db_password=$(openssl rand -hex 32)
  printf 'CLUB_DOMAIN=%s\nCLUB_PROD_SECRET_KEY=%s\nCLUB_PROD_DB_PASSWORD=%s\n' \
    "$club_domain" "$club_secret" "$club_db_password" > .env.production
)
```

Store a protected copy of this file with the club's administrator. Git ignores it. The database password initializes PostgreSQL on its first start. Keep the same file for later starts and upgrades.

## 4. Launch the production services

Define this shortcut in the repository directory. **Repeat the definition each time you open a new SSH session.** It selects the production settings, both Compose files, and the same named volumes each time.

```bash
dc() {
  sudo docker compose --env-file .env.production -p club-production \
    -f compose.yaml -f compose.production.yaml "$@"
}
dc config --quiet
dc up --build -d
dc ps -a
```

| Service | Expected state | Purpose |
| --- | --- | --- |
| `db` | Healthy | Stores club records in PostgreSQL |
| `migrate` | Exited (0) | Applies database migrations and collects static files |
| `web`, `scheduler` | Running | Serve Django requests through Gunicorn and run periodic club jobs |
| `caddy` | Running | Handles HTTPS, serves static files, and forwards requests to Django |

If startup fails, use `dc logs --tail=80 migrate web scheduler caddy db`. The plain `docker compose up` command in the project README starts the local demo. Use `dc` for operations on the hosted instance.

## 5. Check public access and create the first manager

On your laptop, replace the example hostname and run these checks. The first request should redirect to HTTPS. The next two should return `200` with a certificate trusted by your device.

```bash
club_domain=equipment.example.org
curl -I "http://$club_domain/accounts/login/"
curl -fsS -o /dev/null -w '%{http_code}\n' "https://$club_domain/accounts/login/"
curl -fsS -o /dev/null -w '%{http_code}\n' "https://$club_domain/static/css/app.css"
```

Back in the server's SSH session, create the first manager on the fresh database.

```bash
dc exec web python manage.py createsuperuser
```

Enter the user ID, name, and password when prompted. Open `https://YOUR_HOSTNAME/accounts/login/` in a browser and sign in with that user ID and password.

## 6. Invite a member and test a real device

1. As the manager, open **Manage → Members & Invitations** and issue an invitation. Share the club's HTTPS login URL and the code directly with the member. Each code works once and expires after seven days.
2. On a phone using cellular data, open the URL, choose **Sign up with an invitation**, and create a member account. Sign in to confirm the site works outside the server's local network.
3. As the manager, open **Manage → Items → Register item**. Add a test item with at least one part and one photo. Open its edit page and choose **Print QR label**.
4. Scan the label on the phone. A signed-in member should reach that item's detail page at the club's HTTPS hostname and be able to request it. Generate labels from the public site so printed links use the address members can reach.

## Maintain the club instance

- **Back up before an upgrade and on a regular schedule.** For this single-VM setup, schedule a maintenance window, run `dc stop`, and take a provider snapshot of every disk holding Docker's volumes or the checkout. Once the snapshot point is established, run `dc up -d`. Keep a protected backup outside the VM and test recovery on an isolated VM. Verify a manager can log in and open a saved item photo. A database-only backup omits uploaded files.
- **Update from the repository.** From the same checkout on the server, run `git pull --ff-only origin main`, then `dc up --build -d` and `dc ps -a`. Repeat the HTTPS and login checks above.
- **Preserve club data.** Keep the project name `club-production`. PostgreSQL records, private media, and Caddy's certificate data use named volumes. The `-v` option on `dc down -v` deletes those volumes.

| Symptom | What to check |
| --- | --- |
| Public URL times out or shows a certificate error | Confirm DNS points to this server, including any AAAA record. Check inbound 80/443, other processes using those ports, and `dc logs --tail=80 caddy`. |
| HTTPS opens but returns 502, or styles are missing | Run `dc ps -a`. Inspect `dc logs --tail=80 web migrate caddy`. The migration and static collection job must finish successfully. |
| Login form reports a host or CSRF error | Check that `CLUB_DOMAIN` matches the browser hostname exactly. After correcting the file, run `dc up -d`. |
| An existing club looks empty | Check the server, checkout, and Compose project name before creating accounts. The demo and production stacks use different volumes. |

[Project overview](../README.md) · [Account and invitation guide](accounts.md) · [Backend reference](backend.md)
