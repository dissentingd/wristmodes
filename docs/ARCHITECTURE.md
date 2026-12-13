# How wristmodes works

Garmin's public APIs cover health and activity data, not device settings. Wristmodes
works with the files the watch exposes over USB instead. The file formats below were
worked out by comparing snapshots before and after a change made on the watch, building
on [garminctl](https://github.com/DevWolk/garminctl)'s format notes.

## Reaching the watch

`wristmodes/transport.py` runs `wristmodes/scripts/garmin-mtp.ps1`, which uses Windows'
own MTP support (Shell COM): no drivers or extra programs. It lists the watch's `GARMIN\`
folder, copies files off it, pushes new files onto it (never overwriting), and ejects.

- A Garmin is any USB device with vendor id `091E`. In MTP mode it is a device of class
  `WPD`; just after plugging in, some models first show up in a start-up mode for up to
  ~30 s.
- Garmin's USB serial number is the watch's unit id in hex, so eject removes only the
  chosen watch's device nodes. Eject needs a Windows admin prompt, because MTP has no
  "safely remove"; removing the device node makes Windows close the MTP session first.
- Changes are applied by the watch **after the USB session ends**, i.e. at unplug.

## What is read: a snapshot

Every read copies a set of files into a snapshot folder (`model.py`, `paths.py`):

| File | What it is |
|---|---|
| `GarminDevice.xml` | model (part number, name), firmware, unit id |
| `Apps\OUT.BIN` | registry of apps, glances, watch faces, activities: order and visibility |
| `Sports\*.fit`, `MltSport\*.fit` | one activity profile per file (sport type, name, settings) |
| `Settings\Settings.fit` | device settings, including the controls menu |
| `ChngLog\chnglog.fit` | the watch's own log of settings changed on the watch |
| `Apps\IN.BIN`, `NewFiles\` | changes still waiting to be applied (usually absent) |

`snapshot.json` records when the snapshot was taken and which watch it came from.

## `OUT.BIN` and `IN.BIN`: lists

`OUT.BIN` is protobuf: root field 3 → field 2 → repeated field 3 entries. Each entry has
1 id (16 bytes), 2 kind (1 app/activity, 2 glance, 3 watch face, ...), 3 name, 4 hidden,
6 program file (Connect IQ items), 8 native id. Within a kind, entry order is the order on the watch, and `hidden = 0`
means "in the glance loop" or "a favorite in the START list" (`formats/outbin.py`).

To change a list, `formats/registry.py` writes `Apps\IN.BIN`: the same bytes as
`OUT.BIN`, with the entries of one kind rearranged into that kind's slots and their
hidden flags set. Every other byte stays the same, and an unchanged list re-encodes byte
for byte (checked before anything is sent). After unplugging, the watch applies it and
writes it back as its new `OUT.BIN`.

Byte 13 of an entry id holds flags the watch changes itself (favorite, used). With that
byte masked the id identifies an entry across firmware updates, so saved modes keep ids
next to names and still apply if a name changes (`outbin.stable_id`).

## Settings: change files

`formats/changefile.py` builds a FIT "settings change" file (file type 41) with one
message 217 per changed value (message, field, array index, value), put in
`GARMIN\NewFiles\`. The controls menu is field 104 of `device_settings` in
`Settings.fit`: an ordered list of control ids. On the Descent Mk3i the watch applies a
sent controls order but doesn't save it to `Settings.fit`, so a later controls edit on
the watch can bring back the old order. That is why a normal controls load is experimental there; a restore (below) makes it stick.

The watch's own `chnglog.fit` uses the same message 217 records for changes made on the
watch, so settings can be identified by changing them on the watch and reading the log
(`learn.py`), instead of by guessing.

## Settings: restore files

The watch makes a backup of its settings every night, and on Back Up Now, in
`GARMIN\Backup\Backups\settings_backup.bak`: a ZIP of numbered modules (2 = general
settings, i.e. `Settings.fit`; 5 = activity profiles; 8 = app and widget lists; and
others) with a `manifest.json`. A file of the same name in `GARMIN\Backup\Restore\` is
offered for restore at the next unplug. A restore replaces every module: a module missing
from the file is reset to defaults.

`formats/restore.py` therefore copies every module of the watch's own backup byte for
byte and replaces only module 2, with the live `Settings.fit` from the same connection
with field 104 changed (`formats/fitedit.py`). Both settings files are decoded and
compared field by field before anything is sent. The backup must be newer than the last
load and the newest entry in `chnglog.fit`, and at most 30 minutes old. A restored
controls order is saved by the watch and survives its nightly backups.

The restore deletes or resets some Connect IQ app settings (`Apps\SETTINGS\*.SET`),
which are in no module. `restore --finish` puts back each one that differs from the
snapshot taken before the restore, for apps still installed (an entry's field 6 is its
program file name). The MTP transport can't overwrite a file, so a changed file is first
moved off the watch (kept in the snapshot), then the old one is sent.

## The send journal

Because some files lag behind what the watch actually applied, every load is recorded in
`journal.jsonl` (per watch). When a snapshot is older than a load, the editor shows the
loaded lists on top of it; for controls it tracks sent / applied / pending / confirmed
(`journal.py`).

## Watch models and safety

`knowledge/devices/<model>.yaml` describes each model, matched by part number: name,
whether it's a dive computer, its button map and controls map, and what the app may do
there: each capability is `verified`, `experimental` (allowed after the user's OK) or
`unsupported`. Models without a file use `_default.yaml`: lists experimental, controls
unsupported (`devices.py`).

Every load (`apply.py`): read a fresh snapshot → refuse if earlier changes are still
pending → build the files → check them → keep a copy in the snapshot → push → record in
the journal → eject. Dive modes, recognised by their activity profile's sport type, stay
in the favorites unless a mode explicitly allows removing them. Dive settings are never
written.

## Interfaces

All three use the same functions:

- web editor: `web/app.py` + `web/static/index.html`, on 127.0.0.1 only, with Host and
  Origin checks and a per-run token for every change;
- command line: `cli.py` (`wristmodes ...`);
- MCP server for AI assistants: `mcp_server.py`.

Garmin Connect (`connect.py`, optional extra) reads and writes the device settings
Connect keeps for the watch, via the unofficial API in python-garminconnect, using the
user's own sign-in.
