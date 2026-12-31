# Porting checklist

What a printer needs before other people can install Kiln OS on it. It is a
list to copy into an issue or your port's docs and tick off. How to do each
step is in the [porting guide](https://github.com/kilnos-labs/kiln-port-kit/blob/main/docs/porting-guide.md)
of kiln-port-kit; how a printer is described and where its files go is in
[devices.md](devices.md).

Most points come from reviews of real ports: the Creator 5 (#118, #125), the
Snapmaker U1 (#147 to #149, #153), the Adventurer 5M (#152) and the one
HelixScreen program (#150). They are here so that the next port doesn't have to
find them again.

Kiln OS comes as is, and porting is at your own risk. A ticked list says what
was tried, not that nothing can go wrong.

**How to use it**

- Write next to each point *how* you know: on which printer, on what date, or
  "simulated only". "Should work" is not a tick.
- "Not needed here" is a fine answer, with the reason.
- For the first test release, parts 1 to 6 and 9 have to be answered. An open
  point is written in the release notes, in words an owner understands.

## 1. The printer

- [ ] Exact model, and which variants exist (a Pro, a second board revision, more
      memory). Which of them did you test? **How many printers in total?**
- [ ] Variants you haven't tested are named as untested, or the installer refuses
      them. A first start may write firmware to their boards.
- [ ] Every board: its name, chip, port and speed, and what is connected to it.
- [ ] What is found at run time (a chamber heater, a door switch) and what is
      always there.
- [ ] A maintainer who owns the printer and answers questions about it.

## 2. A way back, before the first write

- [ ] A copy of the whole flash on your PC, checksums compared after the copy.
- [ ] The printer's own data kept apart: calibration, serial number, MAC address.
- [ ] Every board's stock firmware file, with its checksum, and where an owner gets
      it. It is never put into the repository, an image or a download.
- [ ] A copy of each board's boot loader where it can be read.
- [ ] A way in when nothing on the flash starts: USB boot mode, SD card, a debug
      connection. **Used once, not only read about.** Does the case have to be
      opened for it? If there is none, say so.

## 3. The boards' firmware

A new owner starts with the vendor's firmware on every board. If nothing changes
that, Kiln OS installs and the printer can't print.

- [ ] Which firmware runs on your printer *now*, board by board? Read it from the
      boards, not from your notes: version, file name, SHA-256.
- [ ] Is that the firmware the release will have? If not, flash the release's files
      on your own printer first.
- [ ] May others use it? The license, and where its source is.
- [ ] One command builds it from the repository (`tools/build_mcu.sh`), and
      someone else gets the same SHA-256. Compare the compiler as well: the
      package and its full version, not only "GCC 10.3".
- [ ] **The version changes whenever the code changes**, for every source that goes
      into the file, not only for Klipper's patches. It doesn't change when the
      code doesn't. The updater can only tell apart what the version tells apart.
- [ ] If a build makes several files for one board, it is clear which one is for
      printing.
- [ ] The boards are checked at every start and updated before Klipper starts.
      An owner never flashes by hand.
- [ ] A board Kiln OS doesn't know gets nothing written, and stays off if it can.
- [ ] No board can get another board's file.
- [ ] The boards' boot loaders are never overwritten: file start and size are checked
      before a write. Where they can be read, compare them before and after.
- [ ] Power cut at every step of a write, simulated at least: the next start
      finishes the job. A note about unfinished work survives a full `/data`.
- [ ] When the owner has to switch the printer off and on, the screen says so, and it
      can't get stuck asking for it.

## 4. Installing

- [ ] From the vendor's system, by the way an owner would use. No tools, no
      opened case, or it says so first.
- [ ] The installer checks the model, the partitions and the space before it writes.
- [ ] It says what is lost (settings, history) and what is kept.
- [ ] Interrupted at every step: the printer still starts something, and running the
      installer again goes on.
- [ ] Nothing depends on a USB stick after the install.
- [ ] **The finished install file, as it will be published, was installed on a
      printer that ran the vendor's system.** A bring-up by hand doesn't count.
- [ ] After it, a print came out without any step that isn't in the instructions.

## 5. The way back for an owner

- [ ] "Return to stock" works from Kiln OS, and you did it once, all the way to a
      print on the vendor's system.
- [ ] It includes the boards: the vendor's firmware is back on every one. Where the
      vendor has its own board update, it is armed before Kiln's first write.
- [ ] It includes the case where Kiln OS doesn't start.
- [ ] It doesn't lose the owner's files or changes without asking.
- [ ] The boot loader: does Kiln leave the vendor's alone? Kiln's own is an option
      the owner picks, never part of an install or an update.
- [ ] What has no way back is written down, in the install instructions too.

## 6. Starting, updating, recovering

- [ ] A start that fails falls back to a system that works. Tried with a system that
      hangs, one that crashes, and one that can't be mounted.
- [ ] Is there a failure *before* Kiln's first script that repeats at every start?
      Say what an owner can do then.
- [ ] Starts are counted before anything that can fail, so a crash can't repeat
      forever.
- [ ] The watchdog runs. Test it with a hang on the printer.
- [ ] A start without a network counts as good once a system was confirmed.
- [ ] A damaged data partition: the owner is asked before a repair that can drop
      files. One interrupted start doesn't hide the data for good.
- [ ] Partitions are looked up on the internal storage only. A USB disk can have the
      same names.
- [ ] An update for another printer is refused before anything is written, and this
      printer's update is refused by the others.
- [ ] An update interrupted at any step, and a second try with the same file.
- [ ] What happens to the settings when an owner goes back to an older version?

## 7. Heating, moving, sensing

- [ ] Every sensor: a reading that is missing, out of range, or *frozen* stops what
      depends on it.
- [ ] Temperature limits fit this hotend and bed, not another printer's.
- [ ] Every heater goes off when the host stops, when a board stops answering and at an
      emergency stop. Tried on the printer.
- [ ] Homing, probing and a full bed mesh stay inside the printer, at the edges too.
      `BED_MESH=none` and other shortcuts don't use another printer's values.
- [ ] A print, a pause and resume, a cancel, a runout, and a failed step in the middle
      of a print.
- [ ] Several heads: a tool change, one that fails, and one with a head missing.
- [ ] Unusual settings kept from the vendor's firmware have their reason written down.

## 8. The screen and the web pages

- [ ] The printer's `device.toml` says what it has, and pages ask for features, not for
      the printer's name.
- [ ] Rotation, touch in all four corners, and the setup from first start to first print.
- [ ] The setup with a slow start: Klipper comes up a minute after the screen.
- [ ] No text names another vendor or a part this printer doesn't have.
- [ ] Texts translated by a machine are marked as such.
- [ ] The camera comes back when its stream ends or the network was late, and no log
      in `/run` can grow without end.

## 9. The code

- [ ] `device.toml` passes `kiln_device.py check`; the device page is generated from
      it.
- [ ] Patches are in the printer's folder with free numbers
      (`tools/check_patch_order.py`). A printer's patch isn't needed by another's.
- [ ] Shared code still does the same on every other printer: run their tests. A new
      behavior for your printer is an option, not a change for all.
- [ ] The build turns off drivers the printer doesn't need, first of all those with
      firmware that has no source.
- [ ] No vendor file in the tree or the images (`tools/check_vendor_free.sh`), and
      nothing personal: network names, addresses, passwords.
- [ ] Code taken from elsewhere is in [borrowed.md](borrowed.md).
- [ ] New commands and status fields are in [plugin-api.md](plugin-api.md), with the
      API version.
- [ ] Tests are in `tools/tests.list` and run without the printer. What can damage a
      printer is tried in a simulator first.
- [ ] `CHANGELOG.md` says what changes for an owner. Entries of old releases stay as
      they are.
- [ ] Every link in the docs leads somewhere in the public copy.

## 10. The release

- [ ] Everything built from the same version and commit
      ([devices.md](devices.md), "Release files from a port's maintainer").
- [ ] The checksum of every file, compared with the maintainer's. **They are the files
      that were tested**, not a new build of the same source.
- [ ] The source of every package whose license asks for it.
- [ ] The release notes say the status (experimental, community, official), how many
      printers it was tried on, and which.
- [ ] The maintainer installed the published file, not a local copy.
- [ ] Someone knows what to ask an owner for when it goes wrong, and who answers.

## The short version

These are the questions a port gets asked last, and should answer first:

1. Which exact firmware is on each board of your printer, and can others use it?
2. How did it get there, and could a new owner do that?
3. Once the vendor's system is replaced, what is the way back?
4. Did you install the finished file on a printer that ran the vendor's system?
5. Do your files have the same checksum as the ones being released?
