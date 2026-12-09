# Wristmodes

Switchable setups for Garmin watches, edited on your PC. **Not affiliated with Garmin.**

A *mode* is a whole-watch setup: which glances are in the glance loop and in what order,
which activities and apps are favorites in the START list, and the order of the controls
menu. Save as many modes as you like ("Everyday", "Work", "Dive trip"), edit them in a
local web page, and load one onto the watch with one USB connection.

> **Status: early.** Verified on the **Descent Mk3i 43mm** only (firmware 28.04). Other
> Garmin watches that store their lists the same way can be read, and loading lists onto
> them is possible after you opt in. If you have another model, a
> [device report](#help-add-your-watch) helps make it supported.

## What works

| | Descent Mk3i | Other models |
|---|---|---|
| Read the watch's setup | verified | experimental |
| Glance loop (order, which are shown) | verified | experimental, needs your OK |
| START list favorites (order, which are favorites) | verified | experimental, needs your OK |
| Controls menu (order only) | experimental: the watch may restore its old order | not supported |
| Watch face (Connect IQ faces) | verified | experimental, needs your OK |

Not supported yet: Garmin's built-in watch faces, notification settings, adding or removing controls,
activity settings. Custom activities must be created on the watch first.

## Requirements

- Windows 10 or 11. The watch is reached over USB (MTP) with Windows' own features, so no
  extra drivers or programs are needed, and it works with Smart App Control turned on.
- Python 3.11 or newer.
- On the watch: USB mode set to **MTP**.

## Install

With [pipx](https://pipx.pypa.io/):

```
pipx install "wristmodes[mcp]"
```

The newest unreleased version, straight from GitHub:

```
pipx install "wristmodes[mcp] @ git+https://github.com/dissentingd/wristmodes"
```

or from a copy of this repository:

```
git clone https://github.com/dissentingd/wristmodes
cd wristmodes
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[mcp]"
```

Then double-click `Start Editor.cmd` (in the copy), or run `wristmodes-editor --open`.
The `[mcp]` part adds the MCP server for AI assistants; leave it out if you don't need it.

## Using it

1. Plug in the watch and wait for its connected screen. In the editor press **Read from
   watch**: a snapshot of its settings files is copied to your PC.
2. Rearrange the Glance loop, Activities & Apps and Controls lists, and save them as a mode.
3. **Load onto watch**: in one go the app reads the watch again, sends the changes, and
   ejects it (Windows asks for admin approval for the eject). Unplug the watch; it applies
   the changes.

Every load takes a fresh snapshot first and checks the file it builds before sending it.
Only list order and visibility are changed.

Example modes for the Descent Mk3i are in `examples/modes/`: copy one into the `modes`
folder of your data folder (`wristmodes where` shows it) and edit it in the editor.

Command line: `wristmodes --help`. How it works inside: `docs/ARCHITECTURE.md`. For AI assistants there is an MCP server
(`wristmodes-mcp`, e.g. `claude mcp add wristmodes -- wristmodes-mcp`).

## Troubleshooting

- **The watch isn't found.** When you connect it to Windows, the watch asks you to
  confirm MTP mode: confirm with the START button. If the watch has a PIN, enter it
  before the connection finishes. Connecting takes about a minute. Only one Garmin
  device can be plugged in at a time.
- **Device Manager shows the watch with error 28** (`USB\VID_091E&PID_0003`): Windows
  remembered that the device had no MTP support. In an admin PowerShell, delete the key
  `HKLM\SYSTEM\CurrentControlSet\Control\usbflags\091E00030001`, then unplug and
  replug the watch.
- **Eject fails:** it needs a Windows admin prompt. Without it, close any window showing
  the watch's files, wait a few seconds, then unplug.

## Safety

This is unofficial software that writes to your watch. Use it at your own risk.
**On a dive computer, check your dive settings after every load.** Dive modes can't be
removed from the favorites unless a mode explicitly allows it, and dive settings are
never written.

## Privacy

Everything stays on your PC, in `%LOCALAPPDATA%\wristmodes\`: snapshots of your watch's
settings files (they include your watch's serial number), your modes, and a log of what
was sent. Nothing is uploaded. The optional Garmin Connect extra (`wristmodes[connect]`)
signs in to your own Garmin account, using an unofficial API, only if you run
`wristmodes connect login`. It needs Python 3.12 or newer.

## Help add your watch

Run `wristmodes report` with your watch's newest snapshot and attach the file it writes
to a new issue. The report describes your model (part number, firmware, list entries,
which settings files exist) and leaves out your serial number and personal data.

## License

MIT. Includes code ported from [garminctl](https://github.com/DevWolk/garminctl) (MIT);
see `THIRD_PARTY_NOTICES`.
