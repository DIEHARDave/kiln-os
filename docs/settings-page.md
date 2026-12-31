# Kiln OS Settings page

Kiln's own settings in the browser: the same pages, rows, order and words as
the rows Kiln's patches add to HelixScreen's Settings
([helixscreen-integration.md](helixscreen-integration.md)). HelixScreen's own
settings (display, sound, language) stay on the screen. One HTML file with
no build step, on every Kiln printer:

```
http://PRINTER/machine/kiln_os/settings/
```

`http://PRINTER/kiln` redirects there. The page is not under `/kiln/`
itself: Fluidd's service worker answers every page load on the printer's
address with its own cached `index.html`, except `/websocket`, `/webcam*`
and `/printer/`, `/api/`, `/access/`, `/machine/`, `/server/`. A browser
that has opened Fluidd once would get Fluidd at `/kiln/`. Typing `/kiln`
in such a browser still shows Fluidd: use the full address, or the link.

## The button in Fluidd and Mainsail

Both interfaces have a Kiln OS button in their side bar (Fluidd above
Settings, Mainsail at the end) that opens the page in a new tab. Their files
stay as released, so their own updates keep it: nginx adds `kiln-nav.js` to
`index.html` as it sends it (`sub_filter`), and the script copies one of the
interface's buttons. An interface that changes its side bar's class names
(`.nav-items`; `.nav-scrollbar`, `.small-list-item`) loses the button until the
script is changed; nothing else depends on it.

A browser that already has the interface keeps its page in the service worker.
nginx therefore also changes the revision of `index.html` in `/sw.js`: Mainsail
fetches the page again by itself, Fluidd shows its "New content available"
message, and the button is there after Reload.

## What it shows

On a wide window the list stays on the left. On a phone it is the screen's own
flow: the list, a page, and the back arrow. The page asks
`GET /machine/kiln_os/info` ([api.md](api.md)) what the printer has and shows
only that.

| Page | What | Through |
| --- | --- | --- |
| Printer | name, address, versions, support status | `info` |
| Run Setup Wizard | opens the wizard on the printer's screen (`setup_wizard`) | `/printer/ad5x_setup/control` `wizard` |
| Nozzle Size | the size, Klipper restarts | `SET_NOZZLE_SIZE` |
| Camera | on or off, start when plugged in, restart, picture size and rate, the live picture (`camera_settings`) | `camera` |
| Plugins | Kiln OS and Community tabs; on, off, install, update, remove, the plugin list | `printer.ad5x_plugins`, else `kiln_plugins`, and the plugin commands |
| Firmware Update | update channel, Moonraker's update manager, Install from a file | `channel`, `/machine/update/*`, `firmware_file` |
| System | web interface, log detail, recovery, return to the maker's firmware, extended memory, Rust Klipper host, kernel, restart, shut down | `/machine/kiln_os/*`, `LOG_MODE`, `/machine/reboot`, `/machine/shutdown` |
| Printer's Screen | the live screen, with taps | `/screen/` |

**Advanced settings** hides the same System rows as the screen's switch. It is
kept in the browser and isn't tied to the screen's own.

**Plugins** follows patches 0005, 0097, 0100, 0118 and 0126: the same groups,
pills, reasons and questions. A plugin with root scripts gets `ROOT=1`, one not
declared for this printer `FORCE=1`, only after the owner said yes to that
question. A command that restarts Klipper loses its own answer, so the page
reads the plugins again afterwards and reports what it finds.

While a print runs (`print_stats` printing or paused) every button that
restarts something or changes the system is off, and a banner says why. The
page follows the printer over Moonraker's websocket. It connects as client type
`other`, so the `kiln_os` component's web interface guard (only the chosen
interface may connect) leaves it alone.

## Install from a file (proposed, not in Moonraker yet)

For the Snapmaker U1: its owners know Local Update, a `.bin` they pick
themselves, and need it most to go back. The page has it, behind the feature
name `firmware_file`. **No Kiln OS lists that feature yet**, so no printer shows
it; only the simulated one does. What the page expects:

| Request | Does |
| --- | --- |
| `GET /machine/kiln_os/firmware_file` | `{"other_system": {"name", "version"}}`: what is in the slot that isn't running, `{}` for nothing |
| `POST /machine/kiln_os/firmware_file` | the file, multipart form field `file`; stored on the data partition; answers `{"name"}` |
| `POST /machine/kiln_os/firmware_file/install?name=` | the root agent runs `u1-update install FILE --reboot`; a refusal (exit 3) is the error, its last line the text |

`u1-update` already tests the whole file before it writes, writes only the
other slot and refuses during a print. Nothing in a `.bin` is signed, so the
tests find damage, not forgery: the endpoint must accept a request only as
Moonraker's other system changes do. Left to do: the Moonraker side, the
agent's request, clearing the uploaded file, free space before the upload, and
a run on a printer.

The page reads the version out of the file's header before the upload
(`tools/u1bin.py` has the format) and refuses a file without it.

## Not yet

- The setup wizard's steps in the browser (`/printer/ad5x_setup/control` has
  them all).
- The rows marked `todo` in `tools/settings-pages.txt`, among them Bed Heat
  Soak, Purge Box and Filament Auto-Refill.
- Russian.

## The same on both sides

`tools/settings-pages.txt` lists every row Kiln adds to the screen and every
row of this page, and where it belongs. `tools/check_settings_pages.py` (run
by `tools/test_settings_pages.py`) fails when either side has a row that isn't
listed, when a row on both has another name, or when the order differs. So a
new setting needs both sides, or a line that says why not:

```
python3 tools/check_settings_pages.py -v     # also lists what is still missing
python3 tools/check_settings_pages.py --tree buildroot/output/build/helixscreen-*
```

The second one also compares with the patched screen of a build. The check
sees names and order, not a row's choices, and not rows made in C++.

## Development

Open the file from a local web server with `?printer=` naming a printer:

```
python -m http.server 8779
http://localhost:8779/index.html?printer=http://10.0.1.173
```

Kiln's Moonraker allows `localhost` origins (`cors_domains`). A test page may
set `window.KILN_DEV` before the script to answer in Moonraker's place.

## Files

| File | In the image |
| --- | --- |
| `buildroot/package/kiln-system/web/settings/index.html` | `/usr/share/kiln/settings/index.html` |
| `buildroot/package/kiln-system/web/settings/kiln-nav.js` | `/usr/share/kiln/settings/kiln-nav.js` |
| nginx `location /machine/kiln_os/settings/`, `/index.html` and `/sw.js` (the button) | `/etc/nginx/nginx.conf` |
