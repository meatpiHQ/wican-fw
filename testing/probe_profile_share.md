# The Share dialog probe: a vehicle profile for the public list

Command: `cd tools/webui_preview && MEATPI_COMPONENTS_PATH=<live components tree> python make_preview.py --fresh && node probe_profile_share.mjs` (and `python make_preview.py --min && node probe_profile_share.mjs`)

Needs: PC, node + jsdom; for the real list a checkout of the branch `main`

The index row and the other stages: [../TESTING.md](../TESTING.md).

## What it covers

A user's request of 2026-12-15: the profile that was edited on the device as
a file that is ready for a pull request. The Share button of Automate >
Parameters > Vehicle Specific opens the on-demand chunk `web/share.js`
(web_ui_v2 README "Share"). The probe drives the dialog over the mock and
reads the files the browser would save:

- **A** the bZ4X with five parameters made by hand: what the dialog says
  about the published profile, a name the list does not know and a unit that
  is not the list's, nothing chosen by itself, Download locked until both are
  settled; the file's form, the published PIDs as they were published, the
  converted expression; no request to the device, the table untouched.
- **B** the same name kept as a new one: description, unit, class; wrong
  entries refused in words; `params.json` is the list's own text plus that
  entry and not a line more.
- **C** everything on Custom PIDs with Cell1 to Cell96 in mV: one item for
  the 96, HV_C_V_001 to 096 suggested by the unit, the unit settled once; the
  tab's init, the PID's own and the RX ID as one chain.
- **D** what travels with a PID on another bus and with a CAN filter, and what
  is left out and named.
- **E** a browser without the internet. **F** a name twice, an empty
  expression, filters alone, nothing to share, the vehicle's name.
- **G** the unit conversions one by one. **H** the saved file built as main
  builds the list and read by the page's own importer: the page's rows.
- **I** every profile of the list picked and shared without an edit, its name
  cut to the 63 characters the device keeps, comes out as it went in. A name the list has twice goes out under its own name again;
  a name the user numbered is asked for.

## The real list

The mock serves 4 cars and about 240 of the list's names. The run that counts
is the one against the branch `main`:

1. Export `main` to a folder of its own (`git archive origin/main
   vehicle_profiles .vehicle_profiles vehicle_profiles.json docs`), then
   `npm ci` in its `.vehicle_profiles`.
2. `node probe_profile_share.mjs --list <folder> --out <files>`: the scenes
   over the real names, scene I over every published profile.
3. Put a scene's `<make-model>.json` into the folder's `vehicle_profiles` (in
   place of the car's own file, where it has one) and its `params.json`, where
   there is one, into `.vehicle_profiles`. `npm run validate` and
   `npm run build` there are the two steps of the check on GitHub; both have
   to pass, and the built `vehicle_profiles.json` may differ in that one car.

Run it again when the list's schema or its tools change on `main`.

## Records

- 2026-12-15: `PROFILE SHARE PROBE PASS` (65 checks), plain and with
  `make_preview.py --min`. Against `main` at b44b399 (90 cars, 346 names):
  63 checks, all 90 profiles come out as they went in. The first run of scene
  I was red: four of them (two Ioniq 5 / 6, the EV6 77kWh, the I-PACE) have a
  name in two PIDs, and the dialog asked the user about the `_2` the page's
  import had made. Four published names are longer than the device keeps (106
  to 161 characters): the dialog took such a car for a new one until it filled
  the name in from the list. The files of scenes A to D pass main's `validate` and
  `build`, each changes one car of the built list, and scene B adds eight
  lines to `params.json`.
- 2026-12-15, in Chrome (Playwright): the dialog at 1280, 1024 (dark) and
  390 px, one and two files saved by one click.
- 2026-12-15, on the bench unit (14c19f457fd9, the dev-v6 build with this
  change, ELF 7b6f322428765824), by hand in Chrome through a tunnel: the unit
  serves `/ui/share.js` when the button is pressed and not before, the
  browser reads both lists from GitHub beside the unit's page (plain http),
  two files are saved and pass main's `validate` and `build`, the page sends
  the unit no write, no unexpected restart, no E line. The table shown was
  put in front of the unit's answer in the browser; the unit's own tables
  were not changed and its image was put back.
- 2026-12-15, the neighbours on the same page: smoke (24 routes, 0 errors)
  and the probes automate, can_filters, filter_bus, groups, j1939,
  param_class, profile_filters, profile_first, car_name, newcar, row_bus,
  setup, std_choice, test_cut, wwh, diag, monitor and backup pass.

## Traps

- jsdom has no `URL.createObjectURL`: the probe keeps the text behind each
  link and records the links that were pressed.
- The dialog saves the second file 400 ms after the first. A browser may ask
  before it lets a page save two files, so both stay as links in the dialog.
- `__mockPreset.params: null` is a browser without the internet; the mock's
  own list is used when the key is missing.
