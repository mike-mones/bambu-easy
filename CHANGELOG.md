# Changelog

All notable changes to bambu-easy. Newest first.

## 0.2.0 — 2026-12-28

A ground-up rewrite so the tool works for anyone with a single-toolhead Bambu Lab printer,
not just one person's P2S.

### Changed (breaking)

- **The designer's settings are kept by default.** Infill, walls, supports and other process
  settings chosen by the model's author are no longer overwritten. Pass `-q fast|standard|quality|premium`
  to replace them with a Bambu quality tier (this answers issue 4).
- **Bambu Studio's own presets are the source of truth.** The vendored `_engine`, the hardcoded
  printer, nozzle and material tables and the bundled "Mike ..." filament presets are gone.
  Printers, nozzles, processes and filaments are read from the installed Bambu Studio, so any
  single-toolhead printer and any filament Studio offers now works.
- **Config moved to a per-user folder** (`~/Library/Application Support/bambu-easy` on macOS,
  `%APPDATA%\bambu-easy` on Windows, `~/.config/bambu-easy` on Linux). An old `printer_config.json`
  is still read when no new config exists. The config is created readable only by its owner.
- Personal settings are now plain data in `config.json` under `filament_overrides` and
  `process_overrides`, for example a custom nozzle temperature for one filament.
- `--install-presets` is now optional. Overrides are written into each prepared file, and Bambu
  Studio 2.9 keeps them when it opens the file (checked in the app on a P2S). The command now
  creates one user preset per config override, named `<Bambu preset> bambu-easy`, instead of
  copying a bundled set.

### Added

- Works with every single-toolhead Bambu Lab printer Studio knows about (A1, A1 mini, A2L, H2S,
  H3C, P1P, P1S, P2S, P3C, X1, X1 Carbon, X1E with Studio 2.9). Dual-toolhead printers are refused
  with a clear message. `-p` picks the printer and `--list-printers` shows the choices.
- `--list-filaments` and wider filament choice. `-f` accepts any filament Studio has for the printer.
- Multi-filament projects keep their own filaments and colours and map each one to the closest preset.
- macOS, Windows and Linux discovery of Bambu Studio, with `BAMBU_STUDIO_CLI`, `BAMBU_STUDIO_DATA_DIR`
  and `BAMBU_EASY_CONFIG_DIR` overrides.
- Real printer errors. A wrong access code, a network problem and a timeout are now told apart
  instead of all reading "did not respond".
- A `--doctor` check for the Studio version and profile library, and setup tips about keeping
  Studio updated and finishing its first-run screen (issues 2 and 3).
- Unit tests that need no Bambu Studio, integration tests that run against a real one when present,
  GitHub Actions on macOS, Linux and Windows, and an MIT license.

### Fixed

- Setup hides access codes and won't reuse one after the printer address or serial changes.
- Selecting another printer model no longer borrows the saved printer's nozzle or AMS.
  An unusable `--slot` now stops preparation instead of being ignored.
- Automatic filament matching no longer substitutes PLA for an unsupported material.
- `--self-test` works without a P2S profile and accepts `-p` and `-n`.
- **A file from another printer now fully becomes a file for your printer.** Bambu Studio's command
  line reads only the keys written in a preset file. Bambu's presets keep most of their values,
  including each printer's bed size and its start, end and filament-change G-code, in the parent
  presets and templates they build on. Earlier versions (0.1.x included) produced files labelled
  for the new printer that kept the old printer's bed size and G-code and still sliced. Presets are
  now fully resolved the way the Studio app does it before they are applied, and a retargeted file
  that still differs from the new printer's bed or G-code is rejected.
- **Multi-plate projects move to the new bed correctly.** Studio lays plates out on a grid sized by
  the bed, so plate 2 onwards landed in the wrong place on a printer with a different bed and failed
  to slice. Each plate is now moved the way Studio does it: centred on a bigger bed, and on a smaller
  bed (or one with a no-print corner) left alone when it fits and centred when it does not. Prime
  tower positions move with their plate.
- **Multi-colour projects keep their prime tower.** When every slot used the same filament preset
  (for example two colours of PLA Basic), Studio's command line assumed one spool and turned the
  prime tower off. It is now kept when the slots have different colours.
- **Multi-plate projects are no longer destroyed.** The old recentring step merged every plate onto
  plate 1. Plates, items and filaments are now checked after preparation and a lost one is an error.
- **Files from other printers no longer fail static validation.** The hardcoded extruder-variant
  assumption broke on current Studio. The real slice is the judge now, and static checks only look
  at the settings bambu-easy itself wrote.
- A failed run no longer leaves a `_ready.3mf` behind. The output is written only after validation
  passes, and temporary folders are cleaned up.
- A missing Bambu Studio is now an error instead of a silent "validation skipped".
- Bambu Studio no longer leaves a `result.json` in the folder you run bambu-easy from.
- Overrides on one filament slot no longer spill into the other slots.
- Removed the unused `trimesh` and `numpy` dependencies. The wheel no longer ships a stray `tests`
  package.

## 0.1.4 — 2026-06-08

### Fixed (BS slice errors on High Flow source 3MFs)

- **`compose_profile()` now hard-pins `nozzle_volume_type=["Standard"]`** (and
  `default_nozzle_volume_type`). Previously a source 3MF from a High Flow
  project (e.g. an 0.8mm High Flow A/B test) leaked `nozzle_volume_type=["High
  Flow"]` straight through retarget. BS could not reconcile that against the
  selected Standard extruder and logged at slice time: `could not found
  extruder_type Direct Drive, nozzle_volume_type High Flow, filament_index ...`.
  Mike's P2S runs Standard-flow nozzles only (0.2/0.4/0.6/0.8 hardened steel —
  no Bambu High Flow hotend), so Standard is the correct invariant. Add a flag
  here if an HF hotend is ever installed. Source of failure: 2026-06-08 0.4/0.6
  solid baskets, both inherited High Flow and had to be patched by hand twice.
  Regression test: `tests/test_engine_compose.py::test_nozzle_volume_type_pinned_standard`.


## 0.1.3 — 2026-06-04

### Fixed (CRITICAL — GUI "Invalid configuration file" on multi-filament sources)

- **MakerWorld 3MFs that embed multiple filaments (one per AMS slot) no longer
  produce a file the Bambu Studio GUI rejects with "Invalid configuration
  file"** — even though the headless BS slice oracle passed `rc=0`. Root cause:
  the old `_normalize_to_single_filament` trimmed a hardcoded ~11-key whitelist
  of per-filament arrays to length 1, while `bake`/`compose` independently
  shrank `filament_settings_id`, `nozzle_temperature`, plate temps, etc. to
  length 1. The remaining ~70 `filament_*` arrays stayed at the source's
  filament count N. The result declared 1 filament in some keys and N in
  others — an inconsistency the headless slicer tolerates (it reads only the
  first entry it needs) but the GUI validator rejects.
- Reducing the project to a *true* single filament is not robust: ground truth
  from a valid single-filament 3MF shows per-key single-filament lengths are
  idiosyncratic (e.g. `flush_volumes_vector` is length 8 for ONE filament), so
  there is no `length = source_len / N` formula.
- **Fix**: replaced `_normalize_to_single_filament` with
  `_normalize_filament_array_lengths`, which reads the SOURCE 3MF's per-filament
  array lengths and re-aligns every per-filament array in the output to the
  source count, **broadcasting the baked value across all slots**. The output
  stays as self-consistent as the GUI-valid source; only the values change. For
  a single-color model the extra slot is harmless (both slots carry the same
  filament). Per-filament keys are detected by `_is_per_filament_key`
  (`filament*` / `nozzle_temperature*` / `*plate_temp*` / cooling-fan keys).
  Idempotent — bare-geometry single-filament sources are untouched.
- Regression coverage: `tests/test_normalize_filament_lengths.py` (4 tests).
  Full suite 43 passing.

## 0.1.2 — 2026-06-03

### Fixed (CRITICAL — off-plate bare-geometry sources)

- **Bare-geometry / web-tool 3MFs (e.g. gridfinitylayouttool.com exports) no
  longer fail BS slice with rc=-50** ("object is not fully inside the plate").
  Root cause: bambu-easy assumed MakerWorld-style pre-arranged sources and had
  no arrange/centre step. When the BS CLI retargets a printer-less 3MF it
  re-centres the mesh's *local* coords to the origin but leaves a build-item
  translation that drops the object off the front of the plate (world Y
  -294..-40 for the gridfinity piece). `--arrange 1` on the BS CLI does **not**
  fix this. Fix: new `_ensure_on_plate()` in `prepare.py` rewrites the build
  `<item transform>` translation so the object's world XY bbox centres on the
  P2S plate (128,128). It runs after the bake/normalize step (so the 256×256
  printable_area is already in place) and before BS slice validation. The step
  is idempotent — files already fully on the plate (all MakerWorld arranged
  sources) are untouched. The CLI now prints a "🪄 Re-arranged object onto
  plate" line when a shift was applied.
  Source-of-failure: `gridfinity-baseplate-5x12-padded-connectors_piece-a.3mf`.

### Fixed

- **PLA Matte / PLA Silk+ now bake the Textured PEI bed at 65°C** (was 55°C).
  The 55°C value in `_engine/print_profiles.py` MATERIALS contradicted the
  VERIFIED first-layer-adhesion temp; every Matte/Silk+ bake was 10°C low.
  PLA Basic stays 55°C, PETG-HF 80°C.

### Tests

- Added `tests/test_ensure_on_plate.py` (centring, idempotency, no-op on an
  already-on-plate file). Suite now 39 passing.

## 0.1.1 — 2026-05-08

### Fixed (CRITICAL — wife test)

- **MakerWorld 3MFs from non-P2S printers no longer crash BS at slice with rc=-17**
  ("The selected printer is not compatible with the process preset in the 3mf").
  Root cause: after auto-retargeting via the BS CLI, the bake step was leaving
  `print_settings_id` empty and `print_compatible_printers` stale (still
  referencing the source printer's nozzle). BS rejected on slice. Fix:
  `_engine/print_profiles.py` `compose_profile()` now injects both fields
  from new `PROCESS_PRESET_IDS` (per nozzle×tier) and `COMPATIBLE_PRINTERS`
  (per nozzle) tables; `_engine/bake_3mf_settings.py` now respects a caller-
  provided `print_settings_id` override instead of blindly clearing it.
  Source-of-failure: `Models/TwistyGolfBall/twisty_golf_ball.3mf` —
  the wife's earlier attempt produced a file BS silently refused to slice,
  with no actionable error in the bambu-easy output.

- **Single-color bakes from multi-filament source 3MFs no longer leave
  orphaned per-filament arrays** that confuse the AMS Send dialog (and
  historically caused real print failures — see `3D Printing/Reference/
  failure-log.md` Mar 19 PSA card holder, where mismatched array lengths
  caused an extruder to default to 0°C). New `_normalize_to_single_filament`
  helper in `prepare.py` trims `filament_colour`, `hot_plate_temp`,
  `cool_plate_temp`, `eng_plate_temp`, `textured_plate_temp`,
  `supertack_plate_temp` (and their `_initial_layer` siblings) to length 1
  whenever the user is baking a single-filament profile.

### Added

- `--slot <SLOT>` flag — pin filament to a specific AMS slot (e.g. `--slot A2`)
  instead of the default "most filled" pick. Matters when multiple slots
  carry the same material (e.g. two PLA Matte spools, different colors).
- `--color <#RRGGBB>` flag — set `filament_colour` explicitly. When omitted,
  bambu-easy now auto-fills from the AMS slot color (via MQTT poll's
  `tray_color`) so the AMS Send dialog displays the correct color
  out-of-the-box.

### Tests

- 36/36 passing (`pytest tests/ -q`). Two `test_end_to_end.py` assertions
  updated to reflect the new `print_settings_id` / `print_compatible_printers`
  injection (regression coverage for the wife-test fix).

## 0.1.0 — 2026-05-07

Initial release. Wife-friendly wrapper around the 3D-printing repo's
proven P2S preparation logic.
