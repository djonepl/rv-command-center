# Deployment

RV Command Center runs as a Docker Compose stack on one Linux machine in the RV. The reference server is an Intel x86-64 mini PC. Any amd64 Linux host with Docker works.

## Containers

| Service | Image | Purpose |
| --- | --- | --- |
| `db` | postgres:16-alpine | All data. Volume `db_data`. |
| `api` | built from `apps/api` | FastAPI backend. Runs database migrations on every start. |
| `proxy` | built from `apps/web` (Caddy) | Serves the web app, proxies `/api`, and provides local HTTPS. |
| `mqtt` (optional) | eclipse-mosquitto:2 | Only starts with `--profile mqtt`. It is not used until a later phase. |

Nothing is exposed to the internet. Use a VPN (for example WireGuard or Tailscale) for remote access.

## 1. Install Docker

On Debian or Ubuntu:

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER   # log out and back in afterwards
sudo apt install -y make git
```

## 2. Get the code and configure

```bash
git clone https://github.com/djonepl/rv-command-center.git
cd rv-command-center
cp deploy/env.example deploy/.env
nano deploy/.env
```

Set at least the following:

- `POSTGRES_PASSWORD`: a long random string, for example from `openssl rand -hex 24`.
- `RVCC_SITE_ADDRESS`: the hostname the family types into the browser (default `rv.home.arpa`).

## 3. Local hostname

Point the hostname at the server's LAN IP in your router's local DNS settings. Most travel routers call this "DNS rewrite", "static DNS" or "hosts". `home.arpa` is reserved for home networks, so it will never clash with a real website.

If your router has no local DNS, use plain HTTP by IP for now by setting the following in `deploy/.env`:

```
RVCC_SITE_ADDRESS=http://
RVCC_COOKIE_SECURE=false
```

Then open `http://<server-ip>`. In this mode, you cannot install the app as a PWA on phones.

## 4. Start

```bash
make up
make ps        # all three services should be "Up" and api "healthy"
```

Open `https://rv.home.arpa`. The first visit shows **Create the admin account**. Add family members afterwards under **Users**.

## 5. Trust the local HTTPS certificate

Caddy creates its own certificate authority on the server, so no internet is needed. Each device has to trust that authority once:

```bash
docker compose -f deploy/docker-compose.yml --env-file deploy/.env cp \
  proxy:/data/caddy/pki/authorities/local/root.crt ./rvcc-root.crt
```

Copy `rvcc-root.crt` to each device and install it:

- **iPhone/iPad:** AirDrop or email the file, install the profile under Settings > General > VPN & Device Management, then turn it on under Settings > General > About > Certificate Trust Settings.
- **Android:** Settings > Security > Encryption & credentials > Install a certificate > CA certificate.
- **Windows:** double-click the file, choose Install Certificate > Local Machine > Trusted Root Certification Authorities.
- **macOS:** open the file in Keychain Access, then set it to Always Trust.

Then open the site and use the browser's **Add to Home Screen** or **Install app** option.

## Updating

```bash
git pull
make backup
make up
```

Migrations run automatically when the API starts.

## Backups

```bash
make backup                                   # writes backups/rvcc-YYYYMMDD-HHMMSS.dump
make restore FILE=backups/rvcc-....dump       # stops the API, restores, starts it again
```

Copy `backups/` off the server regularly, for example to a USB drive. A restore replaces all current data with the backup.

## Demo mode

`RVCC_DEMO_MODE=true` (the default) shows a **Demo** badge and allows `make seed-demo`, which adds four placeholder users (password `demo-pass-1`). Set it to `false` once you use real equipment data.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Browser says "server unreachable" | `make ps`, then `make logs`. Is the device on the RV network? |
| Login works but you are signed out immediately | Using plain HTTP? Set `RVCC_COOKIE_SECURE=false`. |
| Certificate warning | Install the root certificate (step 5). |
| Forgot the only admin password | `make create-admin NAME=rescue` creates another admin. |
