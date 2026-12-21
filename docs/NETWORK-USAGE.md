# Network usage tracking

The Internet page (sidebar › Internet) shows how much data each internet connection used (Starlink and Cellular) and roughly what each device used. It also tracks data plans and usage per stay, and raises alerts.

RVCC does **not** collect this data itself. Your existing **rvcc-archive** collector on Osiris records it into a SQLite file. RVCC reads that file read-only and copies new records into its own PostgreSQL database. The two stay independent:

- The collector keeps recording when RVCC is stopped, updating or broken. RVCC catches up on its next start.
- RVCC never runs SSH, never holds the router key and never changes the router or the archive container.
- If the archive can't be read, RVCC keeps showing the history it already imported and marks it **stale**.

The live parts of the Internet card stay as before: status, modem, carrier, signal, connected devices and WAN priority all come from the GL.iNet API.

## How it works

```
GL-X3000 ──SSH (collector's own key)──▶ rvcc-archive container ──writes──▶ /opt/rvcc-archive/data/traffic.sqlite
                                                                                   │ bind mount, read-only
                                                                                   ▼
                                                               RVCC API container: /archive/traffic.sqlite
                                                                                   │ import every 30 s
                                                                                   ▼
                                                                            PostgreSQL (history)
```

The importer runs every 30 seconds (Settings › Modules › Network › *Archive import interval*):

| Archive table | What it holds | How RVCC counts it |
|---|---|---|
| `wan` | Cumulative interface counters every ~30 s, with the router's boot id | Differences between samples. The first sample is a baseline. Reboots, counter resets, duplicates, out-of-order samples and glitches never produce negative usage or spikes |
| `traffic` | Per-device totals for each BandwidthD interval (~201 s) | Summed, never differenced. Each (router, IP, interval) is stored once, so a re-import changes nothing. `sent` = upload, `received` = download |
| `identities` | IP ↔ MAC ↔ hostname sightings | The MAC is the device's identity. IP history means old traffic is never credited to a new device that later got the same IP |
| `health` | When each collector source last succeeded | Shown on the Diagnostics tab |

Progress is stored in checkpoints (`net_archive_checkpoints`), all of them timestamps:

| Checkpoint | Meaning |
|---|---|
| `wan` | `ts` of the newest WAN sample imported (the table's INTEGER PRIMARY KEY) |
| `traffic_ts` | `ts` of the newest traffic interval imported. Each run re-reads the 2 hours before it (48 hours once an hour), so rows the collector writes late are still picked up; rows RVCC already has are skipped |
| `identities` | newest `last_seen` imported, re-read with a 5-minute overlap |

Unique keys (router + IP + interval time for traffic, router + interface + time for WAN) make every import idempotent.

### Archive retention and maintenance

The collector may delete old rows (for example, keep 90 days) and run `VACUUM`. That is safe:

- No checkpoint is a row number, an OFFSET or a row count. (0.29.0 used the traffic table's rowid, which `VACUUM` can renumber because that table has no INTEGER PRIMARY KEY. 0.29.1 replaced it, and migration 0024 converts the old checkpoint.)
- Deleting rows from the archive never deletes anything from RVCC. RVCC keeps its own copy and applies its own retention (below).
- If the archive is emptied or replaced, the import continues from the archive's newest row. Nothing stalls, and repeated rows are refused.
- Keep at least a few days in the archive, so that RVCC can catch up after being stopped for a while. A row deleted before RVCC imported it can't be recovered.

Only **eth0 (Starlink)** and **rmnet_mhi0 (Cellular)** count as internet use. br-lan, the guest network and tailscale0 are shown for information only and are never added to the totals. Device numbers are estimates and are never added to WAN totals either. RVCC doesn't guess which connection a device used.

## Install

### 1. Check the archive on Osiris

```sh
ls -ln /opt/rvcc-archive/data/
```

You should see `traffic.sqlite`, and usually `traffic.sqlite-wal` and `traffic.sqlite-shm` while the collector runs. Note the owner uid and the permission bits.

### 2. Let RVCC's container user read it

The RVCC API runs as **uid 10001** (non-root). The archive collector runs as its own user (uid 17291 on Osiris) and owns the files. RVCC needs to:

- **search and list the folder** (`rx` on `/opt/rvcc-archive/data`). Without `x` on the folder the database looks *missing* from inside the container, even though it's there.
- **read the database and its WAL files** (`r` on `traffic.sqlite`, `traffic.sqlite-wal` and `traffic.sqlite-shm`). If the WAL files aren't readable, RVCC falls back to the *immutable* read mode and the newest rows only appear after the collector's next checkpoint.

It needs no write access, and should not get any. These ACLs leave the collector's own permissions alone:

```sh
sudo setfacl -m u:10001:rx /opt/rvcc-archive/data
sudo setfacl -m u:10001:r-- /opt/rvcc-archive/data/traffic.sqlite
sudo setfacl -m u:10001:r-- /opt/rvcc-archive/data/traffic.sqlite-wal /opt/rvcc-archive/data/traffic.sqlite-shm
# Default ACL: -wal/-shm files the collector recreates later (after a restart or checkpoint) stay readable:
sudo setfacl -d -m u:10001:r-- /opt/rvcc-archive/data
getfacl /opt/rvcc-archive/data /opt/rvcc-archive/data/traffic.sqlite*
```

(`setfacl` comes from the `acl` package: `sudo dnf install acl`.) If the files are already world-readable (`-rw-r--r--`) and the folder world-searchable (`drwxr-xr-x`), you can skip this step.

Do **not** `chown` the folder to 10001, and do not make it writable for RVCC. The archive container must keep owning and writing it.

Check from inside the API container:

```sh
docker exec rvcc-api-1 python -c "import os; p='/archive/traffic.sqlite'; print('exists', os.path.exists(p), 'readable', os.access(p, os.R_OK), 'writable', os.access(p, os.W_OK))"
```

It should print `exists True readable True writable False`.

### 3. SELinux (AlmaLinux)

```sh
getenforce
docker info --format '{{.SecurityOptions}}'
```

If `getenforce` says **Enforcing** and Docker shows `selinux`, containers can only read files with a container label. You have two options:

- **Recommended:** set `RVCC_ARCHIVE_MOUNT_OPTS=ro,z` in the stack's environment. Docker relabels the directory with the *shared* container label (`container_file_t`). Shared means every container can use it, so the archive container keeps writing as before. Do **not** use `Z` (capital): that makes the label private to RVCC and would lock the archive container out.
- **Or label it once by hand** and keep `ro`:
  ```sh
  sudo semanage fcontext -a -t container_file_t '/opt/rvcc-archive/data(/.*)?'
  sudo restorecon -Rv /opt/rvcc-archive/data
  ```
  (`semanage` is in `policycoreutils-python-utils`.) If the archive container already mounts this directory with `:z`, it already has this label.

To check: `ls -Z /opt/rvcc-archive/data` should show `container_file_t`. If imports fail with "permission denied" while the Unix permissions look right, run `sudo ausearch -m avc -ts recent` to look for SELinux denials.

If `getenforce` says Permissive or Disabled, leave `RVCC_ARCHIVE_MOUNT_OPTS` unset.

### 4. Stack variables (Portainer)

The stack already contains the mount. Its defaults match the archive on Osiris, so usually you only add the SELinux option:

| Variable | Default | Meaning |
|---|---|---|
| `RVCC_ARCHIVE_DIR` | `/opt/rvcc-archive/data` | Host directory that holds `traffic.sqlite` (only the data directory, never the collector's credentials) |
| `RVCC_ARCHIVE_MOUNT_OPTS` | `ro` | `ro,z` on SELinux Enforcing hosts. Always keep `ro` |
| `RVCC_NETWORK_ARCHIVE_PATH` | `/archive/traffic.sqlite` | Path inside the API container |
| `RVCC_NETWORK_ROUTER_ID` | `main` | Name for this router in RVCC's database |

Then go to Portainer › Stacks › rvcc › **Pull and redeploy**. Migration 0023 runs on start. The first import catches up on everything in the archive, and 30 days takes a few minutes. The page fills in as it goes.

### 5. Verify

Open **Internet › Diagnostics** (admins only). All six indicators should be green within a minute:

- **WAN collection** and **Device collection**: the archive got new records recently
- **Archive database**: RVCC can open the file (read mode `read-only`; see below for `immutable`). When it can't, it says why: *Database missing*, *Permission denied* or *SQLite connection failed*. *Stale* means the file is readable but the collector has stopped writing to it
- **PostgreSQL sync**: the last import succeeded
- **Last successful import** and **Latest traffic interval**: recent times

**Import status** shows the last successful import, the newest imported WAN sample and device interval, how far RVCC is behind the archive (synchronization lag), the record counts stored in RVCC next to the row counts in the archive, and warnings such as unreadable WAL files. The tab also shows the checkpoints, the archive's journal mode and the latest raw records (MACs partly masked). *Import now* runs an import immediately. The *Network archive unavailable* alert clears by itself after the next successful import.

From the server you can also confirm the mount is read-only:

```sh
docker exec rvcc-api-1 sh -c 'ls -l /archive && touch /archive/x'   # touch must fail: Read-only file system
```

## Read-only details

- RVCC opens the database with `mode=ro` and `PRAGMA query_only`. The mount is `ro`, so even a bug can't write to it.
- The collector uses SQLite WAL mode. A read-only reader needs the `-wal` and `-shm` files to exist and be readable, which they are while the collector runs, if step 2 is done. If SQLite still can't open it read-only, RVCC falls back to `immutable=1`. That mode reads only the main file, so the newest records appear after the collector's next checkpoint, usually within minutes. Diagnostics shows **read mode: immutable** when this happens. Fix the `-wal`/`-shm` permissions (step 2, default ACL) to get back to `read-only`.
- RVCC never modifies, truncates or deletes the archive. Cleaning up old archive data is up to the collector.

## Settings

Settings › Modules › Network:

- **Starlink / Cellular interface** (`eth0`, `rmnet_mhi0`) and the info-only interfaces with their labels
- **Time zone for usage days.** Leave it empty to follow the RV: the zone comes from the Location module's GPS fix. Times are stored in UTC. Each day, month and billing cycle uses the zone the RV was in at the time. When you cross into another zone, the change applies from that hour on, and past days keep their totals. The day of the change is an hour shorter or longer, so no hour is counted twice or lost. If the GPS fix is lost, the current zone stays. Setting a fixed zone (an IANA name such as `America/Denver`) also applies from the hour you set it. The zone history is listed on the Diagnostics tab
- **Max plausible WAN speed** (Mbps): a counter jump faster than this is treated as a glitch, not usage
- **Retention**: raw WAN samples 7 days, device intervals 30 days, hourly totals 12 months, daily totals forever (0 = keep). These apply to RVCC's own database, never to the archive
- **Alerts**: failover, a daily cap per connection, unusual device use (factor × its 14-day average, minimum GB), collector offline after N minutes, data stale after N minutes

**Internet › Data plans** has one plan each for Starlink and Cellular, each with its own cycle: name, cycle reset day, allowance or unlimited, warning thresholds, monthly cost, overage price and a **billing time zone** (empty = the RV's zone; set the provider's zone if its cycle resets at midnight somewhere else).

How the numbers are worked out:

- **Monitored daily average** = data measured ÷ time actually monitored. Hours the collector wasn't running count as missing, not as zero use, so a gap doesn't pull the average down. Until there are 24 monitored hours in the cycle, the plan says *insufficient history* instead of projecting.
- **Projected** = used so far + monitored daily average × days left. A **7-day rolling average** and the **peak day** are shown next to it.
- **Used before monitoring began**: when monitoring starts partway through a cycle, enter what the provider already shows as used. It is added to this cycle only and drops off at the next reset. The card says what was measured and what was entered.
- **Monitoring start** and **coverage %** are shown, and a cycle that started before monitoring is flagged *partial*.
- **In use**: the share of the period each connection was the active one, from the connection history.
- **Cost per GB**: monthly cost ÷ GB used, so far and projected. Unlimited plans get it too.

## Presence

Each device is **Online**, **Recently active**, **Offline** or **Unknown**:

| Status | Means |
|---|---|
| Online | A MAC-matched **REACHABLE** entry in the archive's `neighbor_presence` table observed less than 150 seconds ago (or the router's live client list shows it connected) |
| Recently active | No live reachability, but nonzero traffic in the last 7 minutes |
| Offline | Reliable disconnection evidence only: a current (< 150 s) **FAILED** neighbor entry for this device |
| Unknown | Anything else: STALE / DELAY / PROBE entries, old observations, or no source. STALE alone is never offline |

`neighbor_presence(ip, mac, state, observed_at)` is written by the collector every 60 seconds and read during the normal archive import (read-only, like everything else). FAILED entries can have no MAC: such an entry is credited to a device only when exactly one device holds that IP with an identity seen in the last 10 minutes; otherwise it is ignored. An archive without the table still imports; presence then relies on the router list and traffic. DHCP leases and identity polling are never proof of activity: they are shown separately as **Seen**.

Devices also show the MAC vendor (from a local OUI database, no internet lookup) and flag randomized (private) MACs.

### Aliases and groups

Each row in Internet › Devices has an **Edit** button for the alias, group and notes (the device page has the full form). The alias replaces the hostname everywhere on the Internet page, charts included; the hostname stays visible in the device details. Default groups: Personal, Computers, Gaming, Media, IoT, Security, Infrastructure, Guests; any other name can be typed. A device without a group is listed as *Ungrouped*. These are stored per device (by MAC) in RVCC, so imports and IP changes never touch them. Filter by group, or **Group by › Group** to see collapsible groups with combined download/upload totals.

## Connection history

Internet › Connections records every change of the active connection, read from the router's live status: from, to, when, how long it lasted, the stay, and whether it was **automatic** (failover, or returning to a higher-priority link), **manual** (priority changed in RVCC or on the router) or unknown. A SIM change on cellular is recorded too. The history starts when 0.30.0 is first deployed; earlier changes can't be reconstructed.

## History periods

Usage history, devices and connections can show the last hour, 6 hours, 24 hours, today, yesterday, 7 or 30 days, this or last month, the billing cycle, this stay, the last stay, or a custom range. Resolution adapts (1 minute up to an hour, then 5 minutes, 15 minutes, hourly, daily). Time with no monitoring is drawn hatched and labelled *missing*, which is not the same as zero use. WAN totals and device estimates are always kept apart.

## Alerts

Each alert fires once per condition and clears by itself:

- A plan threshold crossed (once per threshold per cycle; critical at 100%)
- Daily use above the cap, per connection or combined (once per day)
- A device far above its usual daily use (once per device per day). *Usual* is its use over the last 14 days divided by the days actually monitored, and needs at least 3 monitored days
- Failover from the preferred connection (from the live router status, as before)
- WAN collection stale, archive unreadable or import failing, device collection stale (info)

## Exports

Usage history, the device list and each device's history download as CSV from their tabs (`/api/network/tracking/export/...`).

## Troubleshooting

| Diagnostics shows | Likely cause |
|---|---|
| *Permission denied: … can't open the folder* | The folder lacks `x` (search) for uid 10001: `setfacl -m u:10001:rx /opt/rvcc-archive/data` (before 0.29.1 this showed as "not at …") |
| *Database missing* | Wrong `RVCC_ARCHIVE_DIR`, or the directory didn't exist when the stack started (Docker then mounts an empty folder; redeploy after fixing) |
| *Permission denied* | Step 2 (ACL), or step 3 (SELinux) when the Unix permissions look right |
| *SQLite connection failed* | The file isn't a readable SQLite database: damaged, still being created, or the wrong file. Check `RVCC_NETWORK_ARCHIVE_PATH` |
| Read mode: *immutable*, or a warning that `traffic.sqlite-wal` isn't readable | `-wal`/`-shm` not readable by uid 10001: run the `-wal`/`-shm` line and the default ACL of step 2. If `getfacl` shows `#effective:---` on new files, the collector creates them without group read (umask 077); grant read again after it recreates them, or ask whoever maintains the collector to use umask 027 |
| WAN or Device collection stale, import OK | The collector itself stopped. Check `docker logs rvcc-archive-archive-1`. RVCC catches up once it's back |
| Totals look too low after a long outage | The router's counters were reset during the gap. The first sample after a reboot is counted from the router's uptime, but time the collector wasn't running can't be recovered |

The old per-link *Data used* estimate (from router client counters, 0.27.3) still appears on the Overview tab until the first archive data has been imported.
