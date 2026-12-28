# Kiln OS Settings page

The Kiln-only settings, in the browser. Until now most of them were on the
touch screen only (HelixScreen's Kiln settings). The page is one HTML file
with no build step, on every Kiln printer:

```
http://PRINTER/machine/kiln_os/settings/
```

`http://PRINTER/kiln` redirects there. The page is not under `/kiln/`
itself: Fluidd's service worker answers every page load on the printer's
address with its own cached `index.html`, except `/websocket`, `/webcam*`
and `/printer/`, `/api/`, `/access/`, `/machine/`, `/server/`. A browser
that has opened Fluidd once would get Fluidd at `/kiln/`. Typing `/kiln`
in such a browser still shows Fluidd: use the full address, or the link.

## What it shows

The page asks `GET /machine/kiln_os/info` ([api.md](api.md)) what the
printer has, and shows a card only for the features it lists.

| Tab | Card | Kiln API | Feature |
| --- | --- | --- | --- |
| System | This printer: name, Kiln OS version and status, plugin API, kernel, Klipper host, update channel | `info`, `kiln_host` | always |
| System | Web interface: Fluidd or Mainsail on port 80 | `GET`/`POST webui` | `webui` |
| System | Power: restart Klipper, restart the printer, shut down | `/printer/restart`, `/machine/reboot`, `/machine/shutdown` | always |
| Updates | Update channel: Stable or Test | `POST channel` | `updates` |
| Updates | Software: Moonraker's update manager entries, Update, Check for updates | `/machine/update/*` | always |
| Advanced | Klipper host: klippy or kiln-host | `GET`/`POST kiln_host` | `kiln_host` |
| Advanced | Memory: standard or extended | `GET`/`POST memory` | `memory_mode` |
| Advanced | Kernel: the one running, try the new one again | `GET kernel`, `POST kernel_retry` | `kernel_retry` |
| Advanced | Recovery and stock firmware | `POST boot_recovery`, `POST return_stock` | `boot_recovery`, `return_stock` |

While a print runs (`print_stats` printing or paused) every button that
restarts something or changes the system is off, and a banner says why.
The page follows the print state over Moonraker's websocket. It connects
as client type `other`, so the `kiln_os` component's web interface guard
(only the chosen interface may connect) leaves it alone.

After a restart, a shutdown or a change that restarts the printer, the page
waits for Moonraker to come back and reloads.

## Not yet

The plugins (the Printer Plugins list, install and remove) and the rest of
HelixScreen's Kiln settings come later. A link from Fluidd's and Mainsail's
side bar is still to do.

## Development

Open the file from a local web server with `?printer=` naming a printer's
Moonraker:

```
python -m http.server 8779
http://localhost:8779/index.html?printer=http://10.0.1.173:7125
```

Kiln's Moonraker allows `localhost` origins (`cors_domains`).

## Files

| File | In the image |
| --- | --- |
| `buildroot/package/kiln-system/web/settings/index.html` | `/usr/share/kiln/settings/index.html` |
| nginx `location /machine/kiln_os/settings/` | `/etc/nginx/nginx.conf` |
