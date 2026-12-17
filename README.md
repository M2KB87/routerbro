# RouterBro

Preprograms video routers: button names and routes. Works with an AJA KUMO (16x16, 32x32)
and a Blackmagic Videohub (any size; tested against a fake 10x10 12G so far).
Needs Python 3 only. Replaces KUMO Flow and the Videohub Loader.

**Start:** double-click `RouterBro.command` (or run `python3 main.py`), or use the desktop app (below).

- **Router** (top bar): the model the show is for, with its inputs and outputs (KUMO 1616, Videohub 10x10 12G…).
  It sizes the show and is saved in it, so a show can be built with no router plugged in. `Other size…` takes any size.
- **Router type** (KUMO or Videohub) next to the IP: what to connect to. Each type remembers its own IP.
- **Import draw.io map:** names the buttons from the cables. Label a router output cable `In 3` to set its route.
- **Save / Open show:** a `.json` file with names, colours and routes. No router needed.
  KUMO Flow `.json` shows and Videohub Loader `.txt` shows open too.
- **Read from router:** replaces the names and routes on screen with what the router has now. Colours stay.
- **Send to router:** sends only what differs, then reads each change back. The old setup is saved in `backups/` first; use Open show to bring it back.
- `(don't change)` means that route is not sent.
- **Colours** are only for RouterBro. They're saved in the show but never sent to a router.

## One show, either router
- A KUMO button has two name lines of 20 characters. A Videohub gets one label: the two lines joined with a space.
  A Videohub label read into RouterBro is split into two lines at the space that balances them best;
  one too long for two lines is shortened, with a warning.
- A show doesn't have to match the router's size. What fits is sent and the log lists the rest.
  A route from a source the router doesn't have is skipped. The Router menu changes a show's size.
- Videohub outputs locked by someone else are skipped, with a warning.

Not supported yet: a KUMO with a login password, 16x4 and 64x64 KUMOs.

## Two pages: Build and Live
- **Theme** (top right of either page): Broadcast (default), Neon or Frosted glass. Remembered, and both pages follow it.
  Mockups of all the looks considered are in `design/look-ideas.html`.
- **Build** (`BUILD · no router needed`): make and edit shows. **Table** view for names and colours;
  **Buttons** view to plan routes by pressing a destination, then its source. `Don't change` (or pressing the lit
  source again) leaves that route alone. Nothing switches until you press Send to router.
- **Live** (`Go live →`, `LIVE · connected only`): the router's buttons, switching the real router. Connect first;
  the buttons are locked when not connected or if the connection drops (it retries every 3 seconds).
  - Press a destination: the source feeding it lights up. Press another source to route it at once.
  - **Take mode**: press a source, then **Take**. Esc cancels. **Undo** puts back the last 10 routes, one at a time.
  - Names and colours come from the show open in Build (or **Open show…** here; Build gets it too).
    Names that differ from the router get a ≠, with **Send our names to the router** (backup saved first)
    or **Use the router's names in the show**. With no show open, the router's names are used.
  - Changes made elsewhere (front panel, AJA's web page, Videohub Control) show up: a Videohub reports them at once,
    a KUMO is checked about once a second (names a few at a time, so a rename takes a few seconds).
  - Every route is logged on the page and in `logs/live YYYY-MM-DD.txt`.

## Router on a 169.254 address
The computer needs a 169.254 address too. Find the router's network port with `ifconfig` (`en6` here), then:
`sudo ifconfig en6 alias 169.254.100.1 255.255.0.0`. It lasts until a restart. The app then uses it by itself.
On Windows, a network port with no DHCP server gives itself a 169.254 address after about a minute;
or set one in the adapter's IPv4 settings.
To find a KUMO's name on the network: `dns-sd -B _http._tcp`, then `dns-sd -G v4 <name>.local`.

## Try it without a router
- KUMO: `python3 tools/fake_kumo.py 32 8099`, then use `127.0.0.1:8099` as the IP.
- Videohub: `python3 tools/fake_videohub.py 10 9991`, then pick Videohub and use `127.0.0.1:9991`.

## Desktop app (Mac and Windows)
`desktop/` wraps RouterBro in an Electron window. The app carries its own Python, so nothing needs installing.
It runs the same local server on port 8770 (only one copy at a time: quit `RouterBro.command` first).
Backups, live logs and saved shows go in `Documents/RouterBro/`. Save show opens a Save dialog.

- **Build on this Mac:** `pip3 install -r desktop/requirements-build.txt`, then in `desktop/`: `npm install`, `npm run dist`.
  Out comes `desktop/dist/RouterBro-<version>-mac-arm64.dmg`. `npm start` runs it from the source without packaging.
- **Windows:** run the **Desktop app** workflow on GitHub (Actions tab); the installer is under the run's Artifacts.
  A tag like `v1.0.1` also attaches it to a release. Or build it on a Windows PC the same way (`python` in place of `python3`).
  The Mac app is built here, not on GitHub: GitHub's Macs are often too busy and the job gets cancelled.
- **Not signed by Apple or Microsoft.** On a Mac that downloaded it: right-click the app → Open, or
  System Settings → Privacy & Security → Open Anyway. On Windows: More info → Run anyway.
  Signing needs an Apple Developer ID ($99 a year) or a Windows code-signing certificate.
- The app's version is in `desktop/package.json`.

## Code
- `routerbro/kumo_client.py` (REST) and `videohub_client.py` (port 9990 text protocol) have the same methods,
  so `transfer.py` (read/send a show) works with either. `show.py`: show format and name splitting.
  `net.py`: shared network helpers. `server.py`: local web server.
  `live.py`: the live connection (Live page).
- `web/`: `index.html` + `app.js` (Build), `live.html` + `live.js` (Live), `shared.js` (buttons, colours,
  the working show both pages use). `drawioImport.js` came from the Videohub Loader.
- Settings: `.env` (see `.env.example`). Tests: `python3 -m unittest discover tests`.
- AJA's KUMO REST API examples (which the KUMO code follows) aren't included: they're AJA's. Get them from AJA.

## Licence
MIT. See `LICENSE`. KUMO is a trademark of AJA Video Systems; Videohub is a trademark of Blackmagic Design.
RouterBro is not made by or connected with either company.
