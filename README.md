# bambu-easy

Prepare a Bambu Studio 3MF project for your Bambu Lab printer. You can start with a MakerWorld
download, even if the designer used a different printer.

bambu-easy never starts a print. You review the result in Bambu Studio.

## What it does

1. Reads your project and works out which printer, nozzle and filament it was made for.
2. Retargets it to your printer with Bambu Studio's own profiles, so you do not need to open the
   file in Studio first. The printer's bed, start G-code and filament-change G-code all come from
   your printer's profile. Plates, objects, colours and the designer's own settings (infill, walls,
   supports and so on) are kept.
3. Picks the filament from the spool loaded in your AMS, or from `-f`, or from the file.
4. By default, slices every plate with Bambu Studio's command line.
5. Writes `<name>_ready.3mf` after the checks pass. A successful slice doesn't guarantee a
   successful print.

Printer, nozzle and filament choices come from the profiles in your Bambu Studio installation.

## Supported printers

Every Bambu Lab printer with a single toolhead that your copy of Studio knows about. Run
`bambu-easy --list-printers` to see the exact list. With Studio 2.9 that is the A1, A1 mini, A2L,
H2S, H3C, P1P, P1S, P2S, P3C, X1, X1 Carbon and X1E. Printers with two toolheads (H2D, H2C and
similar) are refused with a clear message for now.

Live printer features (reading the attached nozzle and your AMS spools) have only been tried on a
P2S so far. Everything else is driven by Studio's profiles. Reports from other printers are very
welcome.

## Install

You need Python 3.10 or newer and [Bambu Studio](https://bambulab.com/en/download/studio). Open
Studio once and finish its first-run screen so it downloads its profile library. On that screen,
pick only your own printer and the filaments you own, which keeps Studio's dropdowns short. Keep
Studio up to date, because old versions reject newer files and do not know newer printers.

```bash
pipx install .    # from the downloaded or cloned repository
bambu-easy --setup
```

No pipx? A virtual environment works too:

```bash
git clone https://github.com/mike-mones/bambu-easy
cd bambu-easy
./setup.sh        # macOS and Linux. On Windows run: pip install -e .  then  bambu-easy --setup
```

The setup wizard finds Studio, asks for your printer (optional), saves a config file and runs a
health check. You can skip the printer connection. Without it bambu-easy simply asks which printer
you have.

## Prepare a file

```bash
bambu-easy ~/Downloads/cool_thing.3mf
```

In Bambu Studio, slice `cool_thing_ready.3mf` and check Preview, the nozzle and the filament
mapping before printing. For multicolour projects, check the transitions and prime tower too.

| Flag | What it does |
|---|---|
| `-p P1S` | Target printer. Default is your config, then the file's own printer. |
| `-n 0.6` | Nozzle diameter in mm. Default is the file's. |
| `-f "PLA Matte"` | Filament for every slot. See `--list-filaments`. |
| `-q quality` | Replace the designer's quality settings with a tier (see below). |
| `--slot A2` | Pick a live AMS slot for a single-filament file. Cannot be combined with `-f`. |
| `--color "#FF8800"` | Filament colour. |
| `--bed "Textured PEI Plate"` | Build plate type. |
| `-o out.3mf` | Output path. |
| `--no-open` | Do not open the result in Studio. |
| `--skip-bs-validate` | Skip the test slice. Faster, but you lose the safety check. |
| `--force` | Continue even when the file's nozzle does not match the printer's. |

Other commands: `--setup`, `--doctor`, `--self-test`, `--list-printers`, `--list-filaments`,
`--install-presets`, `--version`.

### Quality tiers

By default the designer's quality settings are kept, which matters for print-in-place models and
anything tuned for a particular result. Pass `-q` when you want Bambu's own quality instead. The
layer height is a fraction of your nozzle size:

| Tier | Layer height on a 0.4 mm nozzle |
|---|---|
| `fast` | 0.28 mm |
| `standard` | 0.20 mm |
| `quality` | 0.16 mm |
| `premium` | 0.12 mm |

### Nozzles

If a printer is connected, bambu-easy compares the file's nozzle with the one on the printer and
stops when they differ, so you do not slice for the wrong hotend. Use `-n` to choose the nozzle on
purpose, or `--force` to continue anyway.

### Filament and AMS selection

For a single-filament project, bambu-easy picks the fullest loaded spool it can match to a
compatible preset. `--slot` requires a connection to the target printer. When `-p` selects a
different model, the saved printer's nozzle and AMS are ignored. Without live data the tool
uses the project's filaments. `-f` overrides the material for **every** slot.

Automatic matching uses the filament ID or preset name, then a generic preset for the same
material. If none matches, the tool stops rather than assuming PLA. Use `--list-filaments -p`
with your model to find a suitable profile.

### Multi-plate and multicolour files

Multi-plate projects keep all their plates. Files with several filaments keep their own
filaments and colours, and each one is matched to the closest Bambu preset.

When a file moves to a printer with a different bed size, each plate's objects are moved the way
Bambu Studio does it: centred on a bigger bed, and on a smaller bed left where they are if they
fit, or centred if they do not. Check the arrangement in Studio's Preview before printing a file
that changed bed size. An object bigger than your bed cannot be fixed this way, and the slice check
will fail.

## Your own filament settings

Settings you want on every print live in the config file, so nothing about your setup has to be
baked into the tool. The file is per user and lives here:

| OS | Location |
|---|---|
| macOS | `~/Library/Application Support/bambu-easy/config.json` |
| Windows | `%APPDATA%\bambu-easy\config.json` |
| Linux | `~/.config/bambu-easy/config.json` |

```json
{
  "printer": {"model": "Bambu Lab P1S", "ip": "192.168.1.50", "access_code": "12345678", "serial": "01P00A000000000"},
  "defaults": {"bed_type": "Textured PEI Plate"},
  "filament_overrides": {
    "PLA Matte": {"nozzle_temperature": 230, "nozzle_temperature_initial_layer": 230},
    "PETG": {"nozzle_temperature": 245}
  },
  "process_overrides": {"wall_loops": 4}
}
```

- A filament selector is a name (`"PLA Matte"`), a material (`"PLA"`) or `"*"` for everything. When
  several match, the most specific one wins.
- Setting names are the ones Bambu Studio uses inside a project, such as `nozzle_temperature`,
  `textured_plate_temp` or `wall_loops`. Names Studio does not use for your printer are ignored.
- Overrides are written into the file you get back, and Bambu Studio keeps them when it opens the
  file (it shows the filament as `* Bambu PLA Matte`, the star meaning "changed for this project").
  If you also want them as named presets you can pick in Studio for files you open without
  bambu-easy, run `bambu-easy --install-presets`. That adds a user preset named
  `<Bambu preset> bambu-easy` for each override. Close Studio first, then reopen it.

The LAN access code is stored in plain text in this file. On macOS and Linux the wizard sets
owner-only permissions. It hides the code during entry and only offers to reuse it for the same
IP address and serial number. Never share the file or paste the code into an issue or pull request.

## Finding your printer details

On the printer's touchscreen, Settings, then WLAN shows the IP address. The serial number is under
Device Info, and the 8-character LAN access code is on the LAN Only screen (you do not need to turn
LAN Only on). The first three characters of the serial say which model you have.

## Environment variables

| Variable | Use |
|---|---|
| `BAMBU_STUDIO_CLI` | Path to the Studio executable if it is not found automatically. |
| `BAMBU_STUDIO_DATA_DIR` | Studio's data folder if it is somewhere unusual. |
| `BAMBU_EASY_CONFIG_DIR` | Use a different folder for `config.json`. |

## Troubleshooting

Start with `bambu-easy --doctor`. It checks Studio, the profile library, your config and the
printer connection and tells you what to fix.

| Message | What to do |
|---|---|
| Bambu Studio was not found | Install it, or set `BAMBU_STUDIO_CLI`. |
| Studio has not set up its preset library | Open Studio once and finish the first-run screen. |
| The access code was rejected | Check the code on the printer. It changes if you reset the printer. |
| Printer did not respond | Check it is on, on the same network, and that the IP has not changed. |
| Nozzle mismatch | Swap the nozzle, pass `-n`, or use `--force` if you know what you are doing. |
| Slice check failed | Update Bambu Studio and try again. If it still fails, open an issue with the message and the source file. |
| More than one toolhead | Dual-nozzle printers are not supported yet. |

Add `--debug` to any command to see the full error.

## Upgrading from 0.1

- The designer's settings are now kept by default. Use `-q` to ask for a quality tier.
- No Bambu presets ship with the tool any more. It reads them from Studio.
- Your config moved to the per-user location above. An old `printer_config.json` in the repo
  folder is still read when no per-user config exists, and `bambu-easy --setup` saves it to the new place.
- The old "Mike" filament presets are gone. Put equivalent settings in `filament_overrides`.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests that need a real Bambu Studio are skipped when it is not installed. The `Reference/` folder
holds general 3D printing notes written for a P2S, and `.github/copilot-instructions.md` tells
Copilot how to help someone set this up.

## License

MIT. See [LICENSE](LICENSE).
