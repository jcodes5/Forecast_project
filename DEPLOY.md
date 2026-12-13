# Deploying ForecastFusion

This guide covers a small production deployment: one box, the FastAPI tile
server, automated GFS + ECMWF ingestion, and HTTPS in front.

## How it fits together

```text
                    ┌──────────────────────┐
  users ──443──▶ Caddy ──8000──▶ web (uvicorn)
                    └──────────────────────┘
                               │ reads
                               ▼
                        data/preprocessed/...
                               ▲ writes
                    ┌──────────────────────┐
                    │ ingest (ingest.py)   │──▶ NOAA AWS S3 (GFS)
                    │ every 30 minutes     │──▶ ECMWF Open Data
                    └──────────────────────┘
```

- `ingest.py` downloads the newest published GFS and ECMWF cycles, preprocesses
  into `data/staging/`, then atomically renames each run into
  `data/preprocessed/`. A `.complete` marker prevents re-ingesting a run.
- The web app stays stateless: it only reads `.npy`/`.json` files. No database,
  no API keys, no background jobs inside the web process.
- Raw GRIB is deleted after a successful publish; the last 4 preprocessed runs
  per model are kept by default (configurable).

No credit card? Jump to [Option C](#option-c-no-credit-card) for Azure for
Students and a home-hosting path.

## Option A: Docker Compose (recommended)

Requirements: a Linux host with Docker Engine and the Compose plugin, ports
80/443 open, and an optional DNS name.

```bash
git clone <your-repo-url> point_forecast
cd point_forecast

cp .env.example .env
# edit .env: DOMAIN=weather.example.com   (or DOMAIN=:80 for IP-only HTTP)

docker compose up -d --build
```

Then:

```bash
docker compose logs -f ingest   # first download/preprocess run
docker compose logs -f web
docker compose ps
```

First ingestion usually takes a few minutes and needs one complete model cycle
to be public. Check `https://your-domain/api/health` and `/api/models`.

Useful commands:

```bash
# Force a specific run (for backfill/testing)
docker compose run --rm ingest python ingest.py --date 20260720 --cycle 18

# One-shot ingestion instead of the built-in loop
docker compose run --rm ingest python ingest.py

# Pull newer code
git pull && docker compose up -d --build

# Inspect/backup the data volume
docker compose exec web ls -R /app/data/preprocessed
docker run --rm -v forecastfusion_forecast_data:/data -v "$PWD":/backup \
  alpine tar czf /backup/forecast-data.tgz -C /data .
```

Everything under `data/` lives in the `forecast_data` Docker volume. Deleting
the volume is safe: the next ingestion rebuilds it.

### IP-only / no domain

Set `DOMAIN=:80` in `.env`. Caddy will serve plain HTTP on port 80 and skip
certificate issuance. Use a domain when you can; Let's Encrypt does not issue
certificates for bare IPs.

### Local smoke test

```bash
DOMAIN=localhost docker compose up --build
# https://localhost  (Caddy internal CA; accept the browser warning)
```

## Option B: Ubuntu + systemd + Caddy (no Docker)

Tested layout: app at `/opt/point_forecast`, service user `forecastfusion`.

```bash
sudo adduser --system --group --no-create-home --home /opt/point_forecast forecastfusion
sudo git clone <your-repo-url> /opt/point_forecast
sudo chown -R forecastfusion:forecastfusion /opt/point_forecast
cd /opt/point_forecast

sudo -u forecastfusion python3 -m venv .venv
sudo -u forecastfusion .venv/bin/pip install -r requirements.txt

# Seed data once before starting the service
sudo -u forecastfusion .venv/bin/python ingest.py
```

Install the units:

```bash
sudo cp deploy/systemd/forecastfusion-web.service /etc/systemd/system/
sudo cp deploy/systemd/forecastfusion-ingest.service /etc/systemd/system/
sudo cp deploy/systemd/forecastfusion-ingest.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now forecastfusion-web
sudo systemctl enable --now forecastfusion-ingest.timer
```

Install Caddy from the official repository, then `/etc/caddy/Caddyfile`:

```caddyfile
weather.example.com {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8000
}
```

```bash
sudo systemctl reload caddy
```

Alternatively use `deploy/crontab.example` instead of the systemd timer:

```cron
*/30 * * * * /opt/point_forecast/.venv/bin/python /opt/point_forecast/ingest.py >> /var/log/forecastfusion-ingest.log 2>&1
```

### Windows host

The same `ingest.py` works on Windows. Schedule it with Task Scheduler (every
30 minutes) and run the web app under a service wrapper such as NSSM:

```powershell
.\point\Scripts\python.exe ingest.py
.\point\Scripts\python.exe -m uvicorn tile_server:app --host 127.0.0.1 --port 8000 --workers 2
```

Do not use `--reload` in production.

## Option C: No credit card

Two paths need neither a credit card nor a public IP:

| Path | Best for | Public URL |
| --- | --- | --- |
| Azure for Students + Dynu | A real server with 24/7 uptime | `https://forecastfusion.dynu.com` |
| Home PC + Tailscale Funnel | A demo from a machine behind CGNAT | `https://<machine>.<tailnet>.ts.net` |

### C1. Azure for Students + Dynu

Azure for Students includes a $100 credit for 12 months and 750 free hours per
month of one B1s, B2pts v2 (Arm), or B2ats v2 (AMD) VM for 12 months (for new
Azure customers). No credit card is required, and the offer can be renewed
yearly while you are a student. Disk, public IP, and egress are billed against
the $100 credit; when the credit runs out the subscription is disabled rather
than billed.

1. Sign up at <https://azure.microsoft.com/free/students> with your school
   email and verify your student status. No payment method is requested.
2. Create a resource group and an **Ubuntu 24.04 LTS** VM:
   - Region: **South Africa North** if the size is available; otherwise try
     West Europe.
   - Size: **B2ats v2** (2 vCPU, 1 GB, AMD) or **B2pts v2** (2 vCPU, 1 GB,
     Arm); **B1s** (1 vCPU, 1 GB) is the fallback. These are the sizes with
     free hours. All have only 1 GB of RAM, so the swap step below matters. If
     you pick the Arm size, choose the **Arm64** Ubuntu image.
   - Authentication: SSH public key. Open inbound ports **22, 80, 443**;
     restrict 22 to your own IP when possible.
   - After creation, open the public IP → **Configuration** → set assignment
     to **Static**, so the address survives a stop/deallocate.
3. Install Docker and add swap:

   ```bash
   sudo apt update
   sudo apt install -y git docker.io docker-compose-v2
   sudo usermod -aG docker "$USER"
   newgrp docker

   sudo fallocate -l 2G /swapfile
   sudo chmod 600 /swapfile
   sudo mkswap /swapfile
   sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```

4. Point Dynu at the static public IP:
   - Create a free account at <https://www.dynu.com>. Free accounts support 4
     hostnames, need no card, and do not expire.
   - **DDNS → Add**: choose a free domain (e.g. `dynu.com`), set the label
     `forecastfusion`, and enter the Azure static IP. If that name is taken,
     pick another label or free domain from the list.
   - Verify from the VM (or Windows): `dig +short forecastfusion.dynu.com` or
     `nslookup forecastfusion.dynu.com`.
5. Deploy:

   ```bash
   git clone <your-repo-url> point_forecast
   cd point_forecast
   cp .env.example .env
   # set DOMAIN=forecastfusion.dynu.com in .env
   docker compose up -d --build
   ```

6. Check `https://forecastfusion.dynu.com/api/health`. Caddy obtains the
   certificate automatically because ports 80/443 were opened in the NSG.

Sign in to the Azure portal at least once every 90 days; Microsoft may remove
compute resources after prolonged inactivity. Add a Cost Management budget
alert so the $100 credit cannot be exhausted silently.

#### Dynamic IP updates (only if the IP is not static)

Create an **IP update password** for the hostname in the Dynu control panel,
then install a five-minute updater:

```bash
mkdir -p ~/dynu
cat > ~/dynu/update.sh <<'EOF'
#!/bin/sh
curl -fsS "https://api-ipv4.dynu.com/nic/update?hostname=forecastfusion.dynu.com&password=YOUR_IP_UPDATE_PASSWORD" > "$HOME/dynu/update.log" 2>&1
EOF
chmod 700 ~/dynu/update.sh
crontab -e   # add: */5 * * * * ~/dynu/update.sh >/dev/null 2>&1
```

A healthy response is `good <ip>` or `nochg <ip>`; `badauth` means the
hostname or password is wrong. Use the dedicated update password, not your Dynu
account password, and URL-encode any special characters in it. With an Azure
static IP, no updater is needed.

### C2. Home PC + Tailscale Funnel

Tailscale's relay accepts the public traffic and forwards it to your machine,
so this works behind CGNAT without port forwarding or a DNS record. Use it for
a demo or a low-traffic thesis site: Funnel is beta, bandwidth is capped, and
it cannot use a custom domain.

1. Install Tailscale on the host and sign in:
   - Windows: <https://tailscale.com/download/windows>
   - Linux: `curl -fsSL https://tailscale.com/install.sh | sh`
2. In the Tailscale admin console, rename the machine (e.g. `forecastfusion`)
   and make sure **MagicDNS** and **HTTPS certificates** are enabled. The
   public URL will be `https://forecastfusion.<tailnet>.ts.net`.
3. If you already started the normal stack, stop it first (`docker compose
   down`; the data volume is kept). Then start the app without Caddy,
   publishing only to localhost:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.funnel.yml up -d --build
   ```

   The override adds `127.0.0.1:8000:8000` and disables the `caddy` service.
   `DOMAIN` in `.env` is unused in this mode. Use the override every time you
   start this stack, otherwise Caddy starts again.
4. Expose it:
   - Windows (Administrator PowerShell): `tailscale funnel --bg 8000`
   - Linux: `sudo tailscale funnel --bg 8000`

   The first invocation opens a prompt to enable Funnel for the tailnet; accept
   it. The `--bg` flag keeps the funnel running across reboots and Tailscale
   restarts. Check with `tailscale funnel status`.
5. Open the `https://<machine>.<tailnet>.ts.net` URL from any device.

Notes:

- Funnel only listens publicly on ports 443, 8443, and 10000; it still forwards
  to local port 8000.
- Do not use Funnel for heavy tile traffic or a commercial service. Move to the
  Azure VM when traffic grows.
- Stop publishing with `tailscale funnel reset`, or repeat the command with
  `off`.
- The home host needs stable power and internet, must not sleep, and Docker
  (Docker Desktop on Windows) must start after a reboot.

## Ingestion behavior and tuning

Defaults:

| Setting | Value |
| --- | --- |
| GFS cycles | 00/06/12/18Z, assumed published 5 h after cycle |
| ECMWF cycles | 00/06/12/18Z, assumed published 7 h after cycle |
| GFS hours | 0 3 6 9 12 24 |
| GFS pressure levels | 1000 925 850 700 500 300 250 200 |
| ECMWF steps | 3 6 9 12 24 |
| Retention | 4 runs/model, raw GRIB deleted after publish |
| Loop interval | 1800 s |

Useful flags:

```bash
python ingest.py --dry-run                       # print commands, do nothing
python ingest.py --model ecmwf                   # one model
python ingest.py --date 20260720 --cycle 18      # force a run
python ingest.py --force                         # re-ingest even if published
python ingest.py --keep-raw --keep-runs 2        # tune disk use
python ingest.py --strict                        # non-zero exit on late cycles
```

A cycle that is not public yet is retried on the next pass. The script falls
back to older cycles, so a delayed publication never leaves the site empty.
Concurrent runs are prevented with `data/.ingest.lock`.

Exit codes: `0` when the service is up to date (including "newest cycle not
published yet"), `1` when ingestion failed and no run exists at all, and with
`--strict`, `1` whenever any attempt failed.

### Disk use

Each run is small (tens of MB of `.npy` once cropped to Nigeria). Raw GRIB is
temporary and removed on success. A 20 GB disk is more than enough; alert at
70% usage anyway. Docker users can reclaim image layers with
`docker system prune -f`.

## Operational checklist

1. The public URL resolves to the host and ports 80/443 are open (for Option C2,
   Tailscale Funnel is running instead).
2. `docker compose up -d --build` (or systemd units) starts both web + ingest.
3. `/api/health` returns `{"ok": true, ...}` over HTTPS.
4. `/api/models` lists both `gfs` and `ecmwf` after the first ingest.
5. Uptime monitor on `/api/health`; alert on non-200.
6. Disk alert; log review (`docker compose logs` or `journalctl -u forecastfusion-*`).
7. Keep the host clock synced (NTP). All scheduling is UTC.
8. Credit NOAA and ECMWF on the site. ECMWF Open Data is CC BY 4.0.
9. Replace `tile.openstreetmap.org` in `static/js/app.js` with a licensed tile
   provider (MapTiler, Stadia, Carto, Thunderforest) or self-hosted tiles
   before public traffic. OSM's tile policy does not allow production use.
10. No secrets are required. If you later add paid ECMWF MARS access, use a
    `.ecmwfapirc` outside git.

## Hosting providers: free or trial options

Prices and offers change; verify at signup. Figures below reflect December 2026.

| Provider | Free offer | Fit for this app |
| --- | --- | --- |
| **Azure for Students** | $100 credit for 12 months; 750 h/month each of B1s, B2pts v2, and B2ats v2 for 12 months; **no credit card** | **Best option if you are an eligible student.** Run one 2-vCPU B2ats/B2pts VM 24/7 on free hours. All free sizes have 1 GB RAM, so add swap; disk, public IP, and egress come out of the $100. Renew annually while enrolled. |
| **Oracle Cloud Always Free** | 2 ARM OCPUs + 12 GB RAM (Ampere A1), 200 GB block storage, 10 TB/month egress, forever; plus 2 small AMD VMs | **Best permanent free tier if you can sign up.** 12 GB is plenty for uvicorn + cfgrib; the ARM wheel for `ecmwflibs` exists for Python 3.12. Caveats: requires a credit/debit card at signup, "out of host capacity" errors, and idle-instance reclamation. |
| **Google Cloud Free Trial** | $300 credit for 90 days; always-free e2-micro (1 vCPU, 1 GB RAM, 30 GB disk, US regions, 1 GB/month egress) | Good for a 90-day demo (use e2-small/e2-medium in Frankfurt/London). Requires a payment card at signup. The forever-free e2-micro works with swap, but builds are slow and egress is tiny. |
| **AWS Free Tier** | New accounts: $100 credit + up to $100 for onboarding tasks, valid 6 months; `t3.micro`/`t4g.micro` eligible | Enough for a 6-month deployment while credits last. Requires a payment card at signup; not a permanent free server. |
| **Home PC + Tailscale Funnel** | $0; no card, no public IP; free `*.ts.net` HTTPS URL | Works behind CGNAT with no port forwarding. Beta, bandwidth-capped, no custom domain. Good for a demo; use Option C2. |
| **Home PC + Cloudflare Tunnel** | $0 plus optional domain | Also avoids CGNAT and supports a custom domain. Needs a Cloudflare account and a domain you control; no inbound ports. |
| **Hetzner / Oracle PAYG** | Not free; CX22 (~€4.4/mo, 2 vCPU/4 GB) or Oracle pay-as-you-go to bypass ARM capacity | Cheapest reliable paid fallback once trials end. |

Notes:

- Avoid free PaaS tiers with ephemeral disks (Render free, Fly.io, Railway,
  Koyeb, Cloud Run) unless you first move generated arrays to object storage
  (S3/R2). This app expects a persistent filesystem.
- Recommended path: if you are an eligible student, use **Azure for Students**
  (no card). Otherwise use **Oracle Cloud Always Free** or the **GCP $300
  trial**; both require a payment card at signup. If you cannot provide a card
  at all, use **Option C2** (home machine + Tailscale Funnel).
- Funnel and free tunnel/PaaS tiers are not sized for public tile traffic. Use
  them for demos and move to a VM when real users arrive.
- The app serves tile PNGs and static assets, so outbound bandwidth matters.
  Oracle's 10 TB/month is far friendlier than GCP's 1 GB/month free egress for
  anything beyond a small demo.

## Troubleshooting

- `No data for ...` or empty `/api/models`: ingestion has not finished yet.
  Run `python ingest.py --dry-run`, then a real run, and check logs.
- `ecCodes library not found` on Linux: `pip install ecmwflibs cfgrib` inside
  the venv; the Docker image already does this.
- Caddy cannot get a certificate: DNS must already resolve to the host and
  ports 80/443 must be reachable; use `DOMAIN=:80` while testing.
- GFS f024 missing: the forecast is still publishing. The next 30-minute pass
  retries; older runs keep the site serving.
- ECMWF cycle missing: 06/18Z cycles come from the `scda` stream and appear
  later than 00/12Z. The downloader probes both streams automatically.
- Dynu hostname does not resolve: check the hostname and IPv4 address in the
  Dynu control panel, then wait a few minutes for DNS propagation. On a cloud
  VM, confirm the public IP is Static and the Dynu A record matches it.
- Dynu updater returns `badauth`: use the hostname's dedicated IP update
  password, not your Dynu account password, and check the hostname spelling.
- DDNS does not make a home connection reachable if your ISP uses CGNAT. Ports
  80/443 cannot be forwarded there; use Tailscale Funnel instead.
- `tailscale funnel` reports that Funnel is not enabled: enable MagicDNS and
  HTTPS certificates in the admin console, and accept the prompt that adds the
  Funnel node attribute to the tailnet policy.
- Funnel URL returns 502 or connection refused: start the stack with
  `docker-compose.funnel.yml` (web must listen on `127.0.0.1:8000`), and check
  `docker compose ps` and `tailscale funnel status`.
- Docker build is killed on a 1 GB Azure VM: add the 2 GB swap file from Option
  C1, or temporarily resize to a larger size and resize back after deploying.
