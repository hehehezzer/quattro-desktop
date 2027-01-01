# Optional Arch desktop

The desktop profile configures the retained Hyprland/Quickshell assets on an **existing Arch Linux installation**. It is separate from Quattro Intelligence and is not an operating-system installer. Start with the selection and safety instructions in the [README](../README.md#optional-arch-desktop).

Quattro Intelligence does not control agents, accounts or desktop sessions. Historical execution launchers referenced by some retained desktop assets are not installed or reconnected by desktop setup. This guide preserves maintenance and third-party asset details, not a claim that every historical integration is provisioned.

The source tree uses generic XDG paths and command names. Install helper
commands into `PATH` or set `QUATTRO_*_COMMAND` overrides before starting
Quickshell. The `ThemeBackground` component ships an original material wallpaper for every
registered theme from `assets/wallpapers`. Set `QUATTRO_WALLPAPER_DIR` to
override that set; missing images retain the native theme-color fallback.

After changing desktop files on a configured Linux desktop:

```bash
qmllint src/quickshell --import-path /usr/lib/qt6/qml  # if available
quickshell -p src/quickshell/shell.qml
qs ipc show
pgrep -a quickshell
```

Keep exactly one persistent Quickshell process. Hyprland-specific reloads require a running compositor and are not part of the hermetic CI gate. The setup script does not reload the current compositor or restart the current shell; choose when to start the configured desktop yourself.

Agent execution launchers and their installed legacy consumers remain outside this setup. Do not point them at Quattro Intelligence as a substitute execution backend.

System panels and the calendar open on the currently focused Hyprland monitor,
including when their controls are clicked on a secondary display.

The bar's media control and the dedicated Now Playing panel select Spotify's
MPRIS endpoint only. Cover art is fetched by `quattro_spotify_art.py` from
Spotify's image CDN into the user's private cache and then displayed from a
local file. A failed fetch leaves the Spotify fallback artwork visible. This
avoids the host Qt/OpenSSL crash observed with direct HTTPS QML images.

Lyrics sample Quickshell's Spotify playback position every 50 ms while playing.
Pause/resume, seeks, rate changes and completed track changes update immediately;
there is no separate extrapolation clock or global lyric offset. The clock still
depends on Spotify reporting playback changes; unreported buffering or inaccurate
source lyric timestamps cannot be corrected by a UI sampling interval.

## Native omp usage limits

The bar and Intelligence panel consume one shared `NativeUsage` singleton.
`quattro_native_usage.py`, installed in `~/.local/bin`, collects supported native
`omp usage --json --redact --no-extensions` reports, loading only the explicit
`~/.omp/agent/extensions/codex-accounts.ts` extension when present.
Only Account 1 is displayed, using the canonical `openai-codex` provider. Usage is read-only: the Intelligence
panel does not expose login, credential selection or account-switching controls.

Collection runs every two minutes with a 35-second timeout and no overlapping
worker. Opening Intelligence or choosing **Refresh** uses the same singleton;
per-monitor bars retain the canonical Account 1 readout. Only account-wide
primary/secondary windows, plan and refresh metadata reach QML. Native
millisecond reset timestamps are converted to seconds. An absent five-hour
window is omitted, never invented as zero usage. When several active logins remain for the canonical provider, the helper reads
only login ordering metadata (read-only) from `~/.omp/agent/agent.db` and displays
the most recently authorized login. It does not modify credentials. If that login
cannot be identified, multiple reports remain ambiguous and no quota is selected.

Private, atomically replaced files under `~/.local/state/quattro/agents/usage/`
preserve last-known-good limits in `native-omp.json` (Account 1). Saved limits
fetched before a newer login are not displayed. Failed refreshes,
snapshots older than fifteen minutes and passed reset times display **Saved**,
not **Live**. Missing limits display **Unavailable**. Messages are fixed recovery
categories; raw provider output, credentials and account identifiers are not
copied into QML or the display cache.

```bash
qs ipc call usage status
qs ipc call usage refresh
```

These commands collect/display limits, not session control. The helper never
invokes login, logout, account switching, invalidation or process-group
cancellation. Native SDK collection may refresh its own caches or OAuth state;
this supported usage command is not a network-isolation guarantee.
Do not restart agent brokers, close terminals or modify ongoing native client
sessions while maintaining desktop assets.

## Terminal integration

The desktop launch shortcut and startup terminal run `foot herdr`: Foot hosts the
Herdr workspace manager, which keeps panes alive across window closes. Foot keeps
JetBrainsMono Nerd Font at 12 points, 24x20 centered padding, a steady block cursor
and an opaque Quattro palette. `quattro-theme` writes the Foot palette and signals
Foot to reload. Herdr uses `[theme] name = "terminal"` so its UI follows that palette,
and `quattro-theme` sends SIGWINCH to attached `herdr` clients (never the server) so
theme changes redraw without restarting panes. Foot cannot draw background artwork,
so the terminal background is the flat palette color.
A builtin-only two-line Bash prompt is sourced from `~/.config/foot/quattro-prompt.bash`
when `TERM_PROGRAM=herdr`; other terminal prompts stay unchanged. Existing shells
keep their live prompt until their next normal startup.

Herdr itself is not in the official repositories; install it separately
(`~/.local/bin/herdr`) and keep `~/.config/herdr/config.toml` user-owned.

`TERMINAL=foot` is the session preference. The XDG terminal priority file names
`foot.desktop`; consumers of that specification additionally need the optional
`xdg-terminal-exec` reference implementation. These integrations must be verified
individually rather than assuming a single universal Linux default terminal setting.

## Instrument desktop and monitoring

Instrument, Instrument Paper and Instrument Ember add flat fields, square controls and neutral active states. Red is reserved for attention. The original five skins remain selectable. The Style menu applies the matching shell, compositor borders and terminal palette without restarting the desktop.

Open Monitoring from the main menu, the CPU/memory readout, or Super+Ctrl+M. Escape closes the sheet. Overview, Processes, Thermals and GPU read actual local counters through `quattro-monitor`; the monitor has no process termination or system control actions. Sampling stops while paused or hidden. Missing rates and unsupported GPU counters show unavailable values; temperature uses degrees Celsius, and first CPU/network samples have no invented rate. Process rows expose PID, executable name and usage without command lines or environments.

The navbar uses the bundled **NDOT 47 (inspired by NOTHING)** face by Interactivate under SIL OFL1.1. It is bundled with all archive notices and its origin metadata; it is not Nothing’s official Ndot-Regular. The installed JetBrainsMono Nerd Font supplies readable terminal and shell measurement text; the shell display heading loads Doto, a dot-matrix face distributed by Google Fonts under SIL OFL1.1, from the bundled local font file. This is a matching display fallback, not Ndot. Icons have an independent font role. No application or browser font preferences are changed.

### Theme artwork and process memory

All eight existing themes have generated original artwork. Published PNGs omit
embedded generation text; `assets/wallpapers/origin.json` records public provenance
and file hashes. No third-party stock or
franchise artwork is downloaded. Originals are 1672×941, the builtin tool's
returned resolution, and are aspect-cropped to each output. This set
uses matching independent monitor backgrounds rather than a stretched panorama.
Theme selection persists in the existing theme.json and updates the shell artwork and terminal palette when the corresponding desktop helpers are installed.

Processes shows individual resident memory (RSS), explicit MiB/GiB units and a
percentage of physical RAM, with name/PID search, sorting and a scrolling list.
Accessible active processes are sampled within fixed count/time limits. Exited,
zombie and unreadable entries are omitted, and partial scans are labeled. RSS
counts shared pages separately per process and must not be summed as system-used
memory. Sampling pauses while hidden or paused; first CPU rates remain unavailable.


## Notifications, application icons and passive hints

The bar's Notifications button opens saved notices on the focused monitor.
The archive keeps up to 100 plain notices for 24 hours in
`$XDG_STATE_HOME/quattro/notifications/history.json` (normally
`~/.local/state/quattro/notifications/history.json`). Its directory is private
0700 and its atomically replaced file is 0600. Native actions and commands are
never archived or replayed. Transient notices are excluded. Clear/remove affects
history; Dismiss closes a current native notice. If storage fails, a visible
message identifies session-only retention. Previously discarded notices cannot
be recovered.

Timed toasts use the sender's duration (or the five-second default), with a
remaining-time label and progress line. Hover pauses and resumes that remaining
time. Critical and zero-timeout notices stay until dismissed and show no fake
countdown. Replacements update one current record. Default card activation and
other live native actions remain available; expiry and user dismissal emit their
distinct native close reasons. `qs ipc call notifications status`, `open` and
`toggle` expose bounded state and panel opening without notice text.

The Apps button retains the application panel. Individual native tray icons
have moved from the bar into that panel, retaining their menus and primary,
secondary and scroll actions. Installed-app and running-window rows resolve
real desktop-entry icons; missing metadata uses an explicit generic fallback.
Window class lookup may be approximate; names and PIDs remain authoritative.

Hover hints use a pointer-transparent overlay with no keyboard focus, a
16-logical-pixel pointer gap and an 8-pixel monitor inset. They avoid the source
control and hide when no safe placement fits. Keyboard focus reveals the same
hint, Escape dismisses it, and the source retains its accessible labels/actions.
Existing `DesktopButton.ToolTip.text` callers share this behavior. Full usage and
monitoring detail remains available in the source panels. See
[hover-tooltips.md](hover-tooltips.md) for the passive rich-content contract.

See [desktop system controls](DESKTOP_SYSTEM_CONTROLS.md) for retained media, weather, Bluetooth and DSP maintenance details, and the [design reference](../DESIGN.md) for visual conventions. These references do not expand the setup feature list.
