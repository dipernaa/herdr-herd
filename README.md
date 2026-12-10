# herd 🐄

Your Herdr agents as a herd of cows.

- **The pasture** (`prefix+m`): every agent as a cow in an ASCII meadow. Cows graze while
  working, lie down chewing when idle, wait by the barn when done, and get stuck in the mud
  when they need you. The sky follows your clock, with real sunrise and sunset for your time
  zone, tonight's moon phase, and cows that fall asleep at night. ←/→ pick a cow, enter
  jumps to it, q heads back to work.
- **Pastoral statuses** in the sidebar, under each agent's real name: grazing, chewing the
  cud, back in the barn, stuck in the mud!, wandered off.
- **A herd census** in the tab bar: `🐄 12  🌱 2  🌾 10`, naming any cow stuck in the mud.
- **A real moo** when an agent finishes in a background workspace, and a cowbell when one
  needs you.
- **A flying cow**: one moo in 250, a cow flaps across the screen. Can't wait?
  `herdr plugin action invoke fly --plugin herd`.

Needs macOS, Herdr 0.9.5 or later, and `python3` (the one that ships with macOS is fine).

## Install

```sh
herdr plugin install dipernaa/herdr-herd
herdr plugin action invoke setup --plugin herd
```

The repo is private, so `install` clones it with your git credentials over HTTPS. If it
can't, run `gh auth setup-git` and try again, or clone it yourself and link it:

```sh
git clone https://github.com/dipernaa/herdr-herd.git ~/herdr-herd
herdr plugin link ~/herdr-herd
herdr plugin action invoke setup --plugin herd
```

`setup` points `~/.config/herdr/plugins/config/herd/current` at the plugin, so the config
below has fixed paths no matter where Herdr keeps the install. Herdr re-runs it every time
it starts; run it yourself after `herdr plugin update`.

## Config

Merge these into `~/.config/herdr/config.toml` (TOML won't take a table twice, so fold
them into any `[ui]` or `[ui.sound]` you already have), then `herdr server reload-config`:

```toml
[ui]
tab_bar_right = [
  { type = "command", command = "python3 ~/.config/herdr/plugins/config/herd/current/herd-status.py", interval_seconds = 3, timeout_seconds = 2 },
]

# Herdr's default agent rows plus state_text, which is what shows the pastoral statuses.
[ui.sidebar.agents]
rows = [
  ["state_icon", "machine", "workspace", "tab"],
  ["agent", "state_text"],
]

# Relative to config.toml's folder.
[ui.sound]
enabled = true
done_path = "plugins/config/herd/current/sounds/moo.mp3"
request_path = "plugins/config/herd/current/sounds/cowbell.mp3"

[[keys.command]]
key = "prefix+m"
type = "plugin_action"
command = "herd.pasture"
description = "visit the pasture"
```

Agents pick up their pastoral statuses on their next status change. To label the whole
herd now:

```sh
python3 ~/.config/herdr/plugins/config/herd/current/herd-labels.py --roundup
```

To see the pasture at night during the day, run it in any Herdr pane with a pretend hour:

```sh
python3 ~/.config/herdr/plugins/config/herd/current/pasture.py --hour 22
```

## What's inside

| File | What it does |
| --- | --- |
| `pasture.py` | the pasture popup (the `pasture` action) |
| `herd-labels.py` | sets the pastoral statuses on each agent's status change |
| `herd-status.py` | the tab-bar census |
| `flying-cow.py` | rolls the 1-in-250 dice when Herdr moos, and flies the cow |
| `herd-setup.py` | keeps the `current` link pointed at this install |
| `herdr_socket.py` | Herdr socket calls the CLI can't make yet (popups) |
| `sounds/` | `moo.mp3`, `cowbell.mp3`, and `make-sounds.py`, which synthesizes the cowbell |

## Credits

The moo is "Cow moo #8" by spurioustransients
([freesound.org/s/513565](https://freesound.org/s/513565/), CC0). It's trimmed to 0.7–2.45s,
high-passed at 100 Hz to cut wind rumble, and leveled to the cowbell (about -22 LUFS). The
cowbell is synthesized from scratch by `sounds/make-sounds.py` (needs `lame`), which also
makes three retired synthetic moos.
