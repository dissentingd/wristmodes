# Contributing

## Adding a watch model

Wristmodes is verified on the Descent Mk3i only. Most of what it does depends on files
that many Garmin watches share, so other models may work, but each one has to be checked.

1. Install wristmodes, plug in the watch (USB mode **MTP**), and press **Read from watch**
   in the editor (or run `wristmodes read`).
2. Run `wristmodes report`, read the file it writes, and open an issue with the
   **Add my watch model** template.
3. If you're willing to test: in the editor, swap two glances and **Load onto watch**
   (you'll be asked to confirm, because your model isn't verified yet). Unplug, check
   the glance loop on the watch, plug in again and **Read from watch**. Say in the issue
   whether the watch shows the new order. Do the same with the START list favorites.

A model becomes supported by adding `wristmodes/knowledge/devices/<model>.yaml` (see
`descent-mk3i-43mm.yaml` and `_default.yaml`): its part numbers, whether it's a dive
computer, and each capability as `verified` (with the firmware it was tested on),
`experimental` or `unsupported`.

## Development

```
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[mcp,dev]"
.venv\Scripts\python -m pytest -q
```

Tests build a made-up watch snapshot at run time (`tests/synthetic.py`). **Never commit
files copied off a real watch**: they contain its serial number and unlock codes. If a
test needs real data, describe the case in an issue instead.

## Safety rules for changes

- Take a snapshot before every write (`apply.sync` does this).
- Never write dive settings. Dive modes stay protected in the favorites unless a mode
  explicitly allows removing them.
- New write paths start as `experimental` for every model until verified on a watch.
