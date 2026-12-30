# Deployment

RV Command Center runs as a Docker Compose stack on one Linux machine in the RV, for example a VM with Docker on an x86-64 host.

The stack publishes **one HTTP port** (default `8088`) and is designed to sit behind a reverse proxy you already run, such as Nginx Proxy Manager. That proxy owns ports 80/443, the hostname and HTTPS. If there is no other proxy on the machine, a standalone HTTPS mode is described at the end.

## Containers

| Service | Image | Purpose |
| --- | --- | --- |
| `db` | postgres:16-alpine | All data, in volume `db_data`. It is not published on the network. |
| `api` | built from `apps/api` | FastAPI backend. Runs database migrations on every start. |
| `web` | built from `apps/web` (Caddy) | Serves the web app and passes `/api` (including WebSockets) to `api`. Publishes `RVCC_HTTP_PORT`. |
| `mqtt` (optional) | eclipse-mosquitto:2 | Starts only with the `mqtt` profile. It is not used until a later phase. |

Nothing is exposed to the internet. Use a VPN for remote access.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | (required) | A long random string, for example from `openssl rand -hex 24`. Keep it safe, because backups need it. |
| `RVCC_HTTP_PORT` | `8088` | The one port published on the server. Pick any free port. |
| `RVCC_COOKIE_SECURE` | `auto` | `auto` marks sign-in cookies Secure whenever the browser used HTTPS. Leave it on `auto`. |
| `RVCC_DEMO_MODE` | `false` | `true` runs the simulators (fake readings, a **Demo** badge) and allows demo data and demo users. Keep it `false` with real equipment: modules without a real provider then show "Not set up" instead of fake values. |
| `TZ` | `UTC` | Server time zone, used for logs. |
| `RVCC_ARCHIVE_DIR` | `/opt/rvcc-archive/data` | Host folder of the rvcc-archive collector's `traffic.sqlite`, mounted read-only for network usage. See [NETWORK-USAGE.md](NETWORK-USAGE.md). |
| `RVCC_ARCHIVE_MOUNT_OPTS` | `ro` | Use `ro,z` on SELinux Enforcing hosts (AlmaLinux). |
| `RVCC_SECRETS_DIR` | `/opt/rvcc-secrets` | Host folder with secret files for the API container, mounted read-only at `/run/secrets`. Used by Atlas (voice token, speech recognition token, optional OpenAI key). See [ATLAS.md](ATLAS.md). |
| `RVCC_SECRETS_MOUNT_OPTS` | `ro` | Use `ro,Z` on SELinux Enforcing hosts. |
| `RVCC_ATLAS_ENABLED` and other `RVCC_ATLAS_*` | `false` | The optional Atlas voice and speech recognition. See [ATLAS.md](ATLAS.md). |

## Option A: Portainer stack (recommended with Portainer)

The repository is private, so Portainer needs a read-only GitHub token first.

1. **Create a token.** On GitHub, go to Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token. Under Repository access, choose only `rv-command-center`. Under Permissions, set **Contents** to Read-only. Copy the token.
2. **Add the stack.** In Portainer, go to Stacks > Add stack and fill it in:
   - **Name:** `rvcc`
   - **Build method:** Repository
   - **Repository URL:** `https://github.com/djonepl/rv-command-center`
   - **Repository reference:** `refs/heads/main`
   - **Compose path:** `deploy/docker-compose.yml`
   - **Authentication:** on. Use your GitHub username and the token as the password.
   - **Environment variables:** add `POSTGRES_PASSWORD` and, if 8088 is taken, `RVCC_HTTP_PORT`. Leave everything else on its default.
3. Click **Deploy the stack**. The first deploy builds the images, which takes a few minutes. Afterwards, `rvcc-api-1` should show as *healthy*.
4. Check it works by opening `http://<server-ip>:8088`.

**Updating:** open the stack and click **Pull and redeploy**. Portainer fetches the new code and the stack rebuilds the images (`pull_policy: build`), reusing cached layers so an update takes a minute or two. Migrations run automatically. Check the version under **Account**, which shows the server and app versions. Open browsers, TVs and the kiosk tablet reload themselves within about five minutes.

**Home Assistant:** the RV server must be able to reach Home Assistant (`http://10.100.0.20`, port 80). Nothing needs to change in the stack; the address and token are entered in the app. See [HOME-ASSISTANT.md](HOME-ASSISTANT.md).

**If an update does not seem to arrive** (the version under Account stays the same):

1. Confirm Portainer pulled the new commit: the stack page shows the current Git commit next to the repository.
2. Click **Pull and redeploy** again and wait for the build to finish. Then go to Images and check that `rvcc-api:local` and `rvcc-web:local` were created a few minutes ago.
3. If they are old, delete both images in Portainer (Images, select them, Remove, with Force on) and redeploy. This forces a clean build; your data lives in volumes and is not touched.
4. On a browser that still shows the old screens, do a hard refresh (Ctrl+Shift+R). In Fully Kiosk Browser, use **Clear cache** in its settings.

## Option B: command line

```bash
git clone https://github.com/djonepl/rv-command-center.git
cd rv-command-center
cp deploy/env.example deploy/.env     # set POSTGRES_PASSWORD (and RVCC_HTTP_PORT if needed)
make up
make ps
```

**Updating:** `git pull && make backup && make up`.

## Hostnames and HTTPS with local DNS and Nginx Proxy Manager

The suggested naming scheme gives each service on the RV LAN a `.home` name, all pointing at the Docker server. It works with AdGuard Home or Pi-hole as the local DNS. Nginx Proxy Manager then sends each name to the right service:

| Name | Goes to |
| --- | --- |
| `control.home` | RV Command Center (`http://<server-ip>:8088`) |
| `nas.home` | NAS web interface |
| `pihole.home`, `npm.home`, `portainer.home` … | the other admin tools, if you want them |

The hostname is not built into the app, so you can use any name. `.home` is not a public internet domain, so it only works through your local DNS. If you would rather use the officially reserved private suffix, `.internal` (for example `control.internal`) works the same way.

1. **DNS: point every `.home` name at the server.** This is a one-time wildcard, so new names need no further DNS changes. Set it on whichever DNS server your router hands out. If the router hands out two servers, set it on both, because devices may ask either one.
   - **AdGuard Home:** go to Filters > DNS rewrites > Add DNS rewrite. Set the domain to `*.home` and the answer to the server's LAN IP.
   - **Pi-hole v6:** go to Settings > All settings and switch the toggle at the top right from Basic to **Expert**, otherwise the option is hidden. Then, under Miscellaneous, add the line below to `misc.dnsmasq_lines` and save.
   - **Pi-hole v5:** put the same line in `/etc/dnsmasq.d/02-home.conf` inside the Pi-hole container, then restart it.

   ```
   address=/home/<server-ip>
   ```

   Check it from any device: `nslookup control.home` should return the server's IP. On Android phones, set Settings > Network > Private DNS to **Off**, otherwise the phone bypasses your DNS.
2. **Nginx Proxy Manager proxy host.** Go to Hosts > Proxy Hosts > Add Proxy Host:
   - **Domain names:** `control.home`
   - **Scheme / Forward host / Port:** `http`, the server's LAN IP, `8088`
   - Turn on **Websockets Support**. Live updates need it.
   - Turn on **Block Common Exploits**.

   Repeat this for `nas.home` and any other names you want.
3. **A local certificate authority.** Let's Encrypt cannot issue certificates for `.home`, which also suits offline use. Instead, create your own small certificate authority (CA) once. Every device trusts it once, and after that you can issue a certificate for any `.home` name. Run this on the server and keep `home-ca.key` private:

   ```bash
   mkdir -p ~/home-ca && cd ~/home-ca
   # The CA, valid for 10 years. Only do this once.
   openssl req -x509 -newkey rsa:4096 -nodes -days 3650 -keyout home-ca.key -out home-ca.crt \
     -subj "/CN=RV Home Local CA" -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign"

   # A certificate for one name. Repeat with nas.home and so on.
   NAME=control.home
   openssl req -newkey rsa:2048 -nodes -keyout $NAME.key -out $NAME.csr -subj "/CN=$NAME"
   printf "subjectAltName=DNS:$NAME\nextendedKeyUsage=serverAuth\n" > $NAME.ext
   openssl x509 -req -in $NAME.csr -CA home-ca.crt -CAkey home-ca.key -CAcreateserial -days 825 -sha256 -extfile $NAME.ext -out $NAME.crt
   ```

   In NPM, go to SSL Certificates > Add SSL Certificate > Custom and upload `control.home.crt` and `control.home.key`. Then, in the proxy host's **SSL** tab, choose that certificate and turn on **Force SSL**.
4. **Trust the CA on each device** by installing `home-ca.crt` (not the per-name files):
   - **iPhone/iPad:** AirDrop or email the file, install the profile under Settings > General > VPN & Device Management, then turn it on under Settings > General > About > Certificate Trust Settings.
   - **Android:** Settings > Security > Encryption & credentials > Install a certificate > CA certificate.
   - **Windows:** double-click the file, choose Install Certificate > Local Machine > Trusted Root Certification Authorities.
   - **macOS:** open the file in Keychain Access, then set it to Always Trust.

Open `https://control.home`. Type the `https://` the first time, because some browsers treat an unknown ending like `.home` as a search. The first visit shows **Create the admin account**. Add family members afterwards under **Users**. On phones and tablets, use **Add to Home Screen** to install the app.

Plain `http://<server-ip>:8088` keeps working on the LAN for troubleshooting, but installing the app as a PWA needs HTTPS.

To put RVCC on an iPhone or iPad, open the HTTPS address in Safari and choose **Share > Add to Home Screen**. The name *RVCC* is filled in. If an older shortcut still shows the old icon, add a new one, check it, then remove the old one.

## Backups

From the command line on the server (this works for Portainer stacks too):

```bash
mkdir -p ~/rvcc-backups
docker exec rvcc-db-1 pg_dump -U rvcc -Fc rvcc > ~/rvcc-backups/rvcc-$(date +%Y%m%d-%H%M%S).dump
```

Restore (this replaces all current data with the backup):

```bash
docker stop rvcc-api-1
docker exec -i rvcc-db-1 pg_restore -U rvcc -d rvcc --clean --if-exists --no-owner < ~/rvcc-backups/<file>.dump
docker start rvcc-api-1
```

With a command-line install, `make backup` and `make restore FILE=...` do the same. Copy the backups off the server regularly, for example to a FreeNAS dataset.

## Demo mode

To add four placeholder users (password `demo-pass-1`), run `docker exec rvcc-api-1 python -m rvcc.cli seed-demo`. This needs `RVCC_DEMO_MODE=true`.

## Standalone HTTPS (no other reverse proxy)

On a machine where nothing else uses ports 80/443, Caddy can serve HTTPS itself with its own local certificate authority. Set `RVCC_SITE_ADDRESS=control.home` and start the stack with both compose files:

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.https.yml --env-file deploy/.env up -d --build
```

Install Caddy's root certificate on each device, the same way as in step 4 above:

```bash
docker cp rvcc-web-1:/data/caddy/pki/authorities/local/root.crt ./rvcc-root.crt
```

## Troubleshooting

| Symptom | Check |
| --- | --- |
| "Server unreachable" | Is `rvcc-api-1` healthy in Portainer? Check its logs. Is the device on the RV network? |
| Page loads but stays "Connecting…" or "Disconnected" | Turn on **Websockets Support** on the NPM proxy host. |
| Signed out immediately after signing in | Leave `RVCC_COOKIE_SECURE` on `auto`. |
| Certificate warning | Install `home-ca.crt` on that device (step 4). |
| `control.home` opens a web search | Type `https://control.home`, and check that `nslookup control.home` returns the server's IP. |
| Port 8088 already used | Set `RVCC_HTTP_PORT` to another free port and update the NPM forward port. |
| Forgot the only admin password | `docker exec -it rvcc-api-1 python -m rvcc.cli create-admin rescue` creates another admin. |
