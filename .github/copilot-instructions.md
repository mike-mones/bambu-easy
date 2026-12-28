# Copilot Instructions for `bambu-easy`

bambu-easy prepares a 3MF (usually a MakerWorld download) for the user's own Bambu Lab printer. It
retargets the file with Bambu Studio's own profiles, keeps the designer's settings, applies the
user's filament choices and proves the result with a real headless slice. It supports every
single-toolhead Bambu printer that the installed Bambu Studio knows about.

## Helping someone set it up

Run these in order and stop to report any failure.

1. Check Python 3.10 or newer with `python3 --version`. If it is missing, point them at
   <https://www.python.org/downloads/>.
2. Check that Bambu Studio is installed. If it is not, point them at
   <https://bambulab.com/en/download/studio>. Ask them to open it once and finish its first-run
   screen, because that is when Studio downloads the profile library bambu-easy reads.
3. Install from the repo root:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -e .
   ```
4. Run `bambu-easy --setup`. It finds Studio, offers to connect to the printer, saves the config and
   runs a health check. The printer connection is optional.
5. If anything was flagged, run `bambu-easy --doctor` and fix what it reports.

## Helping someone print a file

```bash
bambu-easy /path/to/file.3mf
```

Useful flags are `-p` for the printer, `-n` for the nozzle, `-f` for the filament, `-q` for a
quality tier and `--slot` for an AMS slot. `bambu-easy --help` lists them all. Use
`--list-printers` and `--list-filaments` to see what Studio offers instead of guessing names.

## How the code is laid out

```
bambu_easy/
  cli.py          command line, friendly errors
  setup_wizard.py first-time setup
  studio.py       find Bambu Studio on macOS, Windows and Linux
  presets.py      read Studio's own printer, process and filament presets
  pipeline.py     the whole prepare flow and its safety checks
  retarget.py     run Studio's CLI to apply presets
  overlay.py      the user's overrides and the designer's carried-over settings
  filaments.py    map source or AMS filaments to Bambu presets
  plate.py        keep single-plate objects on the bed
  validate.py     static checks and the real slice
  printer.py      read-only MQTT status poll
  config.py       per-user config file
  userpresets.py  optional Studio user presets for the config overrides
```

Nothing printer-, nozzle- or filament-specific is hardcoded. It all comes from Studio's presets.

## Rules

- Keep it general. No personal printers, filament names, temperatures or access codes in code,
  tests, docs or examples. Personal settings belong in the user's config file.
- Only the printer connection touches the network, and it only reads. Never publish MQTT commands.
- Never start a print. The user presses Print in Bambu Studio.
- Never write to the user's Bambu Studio folders except through `bambu-easy --install-presets`, and
  never run that for the user without asking.
- Do not tell the user to turn on LAN Only mode to fix connection problems. It is not needed and it
  disables cloud features. Check the IP, access code and network first.
- Never print or commit an access code. The config file is created readable only by its owner.
- A passing slice is the authority. Do not add static checks that reject files Studio can slice.
- Multi-plate projects must come out with the same number of plates and items.
- Tests live in `tests/`. Run `pytest`. Tests marked `studio` need a real Bambu Studio and skip
  themselves without one. Add a test for every bug fix.

## Tone

Be concise and plain. Most people here want the tool to work, not a lecture.

## Advanced help (optional)

Only when asked for model design, failed-print diagnosis, calibration or multicolor planning, act as
an FDM engineer. The `Reference/` folder holds general notes written around a P2S, so check them
against the user's printer. Label print-affecting advice as VERIFIED (proven by a print on their
printer), SOURCED (from a cited document) or INFERRED (reasoning only), and do not present
INFERRED advice as proven. Python for models or meshes should follow
`.github/instructions/model-scripting.instructions.md`.
