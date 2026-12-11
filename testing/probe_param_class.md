# Class, Min and Max of a parameter on Automate > Parameters, over the mock

Command: `cd tools/webui_preview && MEATPI_COMPONENTS_PATH=<live components tree> python make_preview.py --fresh && node probe_param_class.mjs` (and `python make_preview.py --min && node probe_param_class.mjs`)

Needs: PC, node + jsdom

The index row and the other stages: [../TESTING.md](../TESTING.md).

## What it covers

Ali, 2026-12-11, on a CAN filter of his own (0x563, `[B4:B5]/72`, %):
"looks like we don't have class, unit and others like PIDs parameters?".
Unit was there. Class, Min and Max had no field in any list of the page,
for the PIDs as little as for the CAN filters: a profile, the scan (the
SAE table) or a DBC file brought them, the page sent them back as stored,
and a row typed in by hand could not get them. The 4.x page had the three
as columns of every parameter.

He asked for a mock-up first, with what each list's parameters carry
today. From it he chose the second line on demand: every parameter row of
the PID lists (Standard, Vehicle Specific, Custom) and of the CAN filters
lists ends in a small arrow that opens a line with Class, Min and Max.

What the three do on the device: `class` is the sensor's kind in Home
Assistant and the dashboard tile's icon; `min` and `max` are the tile's
range and bound the decoded value. A standard OBD PID outside a limit is
set to the limit, every other row (custom, vehicle-specific, a J1939
group, a CAN filter) is dropped (`autopid_bounds.c`, `autopid_filter.c`).

What the page must hold to, and the probe checks:

- a field nobody touched goes back as stored (a profile writes its limits
  as strings, `"0"` and `"105"`, and a class `"none"`);
- an edited limit goes as a number, an edited class in lower case without
  blanks, an emptied field drops its key;
- looking (opening and closing lines) stages nothing.

The probe's table: a standard PID with the SAE table's class and range, a
J1939 group, a custom PID with nothing, a vehicle-specific PID as a profile
stores it (limits as strings, a class "none", a `type`), the vehicle's
filter with a class and a custom filter with nothing (the filter of the
report). Three boots of the Automate page:

- **A** (Custom PIDs) a parameter row ends in an arrow, closed and not
  marked, with its tooltip; the row keeps its fields; nothing of the line
  is in the page before it is opened; the head row has a place for the
  arrow; opened, the line has Class, Min and Max, each with its label,
  empty, with the placeholders "none" and "no limit"; the limits are number
  fields that take a fraction; the info button opens a bubble that says
  what the three do and that a value outside is dropped, and closes it.
- **J** one list of classes on the page (`datalist#prm-classes`), the Class
  field points at it, and it offers the classes a car's values have.
- **B** an edit: " Temperature " reads `temperature`; Unsaved edits shows;
  Min above Max marks both fields and says why; put right, the marks go;
  the arrow is marked and its tooltip names the three.
- **C** the line is still open and filled after the list was built again;
  the arrow closes it and stays marked.
- **D** the same line on a parameter of a custom CAN filter, with the same
  bubble.
- **E** Apply: the custom PID's and the custom filter's parameter carry the
  class and the limits as numbers; the standard PID, the J1939 group, the
  vehicle's PID (limits as strings, the type) and the vehicle's filter go
  byte for byte.
- **F** (Vehicle Specific) a profile's row: three parameters, each with an
  arrow, marked for a limit or a class; the tooltip leaves the class "none"
  out; the line shows what the profile stored; with the class and Max
  emptied the arrow stays marked for Min alone; Apply: the emptied fields
  dropped their keys, the untouched Min is still the stored string, the
  other parameters and the `type` as stored.
- **G** the vehicle's CAN filter: the arrow marked for its class, the line
  shows it; with limits typed, Apply keeps the tag `profile: true` and the
  class and adds the limits.
- **H** (Standard PIDs) the SAE table's class and range shown; the bubble
  says a standard PID's value outside is set to the limit and where the
  three come from; a J1939 group's bubble says the value is dropped; an
  edited Max goes as a number, the rest of the row and every other row as
  stored.
- **I** opening and closing lines leaves nothing unsaved, on either tab.
- **K** no page error in the three boots.

## What it does not cover

- **The layout.** jsdom lays nothing out: that the line is one row high and
  nothing runs out of the card is a look at the page in Chrome (the record
  below).
- **The device.** What the unit does with the three is the page leg of
  `.\test.ps1 canfilters` (legs p8 and p9, [canfilters.md](canfilters.md));
  the limits themselves are the host test `test_bounds.c` and
  [autopid_bounds_bench.md](autopid_bounds_bench.md).
- **Home Assistant.** The integration reads `class` and `unit` from the
  tables the device pushes; nothing of it runs here.

## Records

**2026-12-11: `PARAM CLASS PROBE PASS`, 60 of 60, on the plain page and on
the minified one** (668,809 to 545,376 characters). On the page as it was
before the change (the `web_ui_v2` tree of components `8d261f7`): red at
the first check of leg A ("the parameter row ends in an arrow"), where the
probe stops. The probes that touch the tables, after the change, on the
plain page and on the minified one, all green: CAN filters 86 of 86,
Automate, profile filters 41 of 41, the row bus, the filter bus (28), J1939,
the standard choice (66), groups 27 of 27, the dashboard and its layout,
the new car (14), profile first (56), the cut reply, destinations; the
smoke run on the minified page: 24 routes, 0 errors. In Chrome (the
minified page, Playwright): no page error; the opened line is one row high
(42 px) with nothing outside the card at 1100 px, at 1024 px and with a
phone emulated, on Custom PIDs, Vehicle Specific and Standard PIDs.

## Traps

- **A standard row's name is text.** Its first input is the RX ID. A
  helper that takes a row's first input for its name finds no standard row
  (the probe's `rowName` reads `.main > .nm` first).
- **The page's viewport is fixed at 1024 px** (`<meta name="viewport"
  content="width=1024">`): a phone shows the desktop layout, zoomed out. A
  browser test at 390 px without the phone emulated (`isMobile: true` in
  Playwright) shows the narrow-window layout, which no phone gets, and an
  overflow of the parameter rows that was there before this change.
- **`sed -i` in Git Bash takes the CRLF out of `index.html`** (the working
  copy has CRLF line ends): the whole file then reads as changed. Edit it
  with the editor, or with Python in binary mode; `git ls-files --eol`
  shows the state (`w/crlf`).
- **The line's fields exist only after the first opening.** A check that
  looks for `.prm-more input` on a closed line finds none, on purpose.
