# Creator 5: what changed

Experimental. Releases have files for it from v1.3.1 on
([first-install.md](first-install.md), which says what was tested). Kiln OS writes its
own firmware to the printer's four boards at its first start. This is jolting's work (PR #125). Changes up to
v1.3.1-rc8 are in `CHANGELOG.md`.

## Unreleased

- **a dirty nozzle no longer ends the measurement on the bowl.** The page stays, says which tool couldn't be measured, and offers to clean that one and go on, to measure it again as it is, or to keep the old values. The page shows where on the nozzle something sticks out, seen from below. The tools already measured stay measured, and the run always ends with the build plate back on.

- **the motor ripple calibration no longer gets stuck on one spot.** At one speed and direction it could reject every try, keep an old correction, and still report "88 % less ripple". It now tries smaller changes, then the correction of the speeds next to it, and names a spot that is still rough.

- **the four tools switch themselves on.** Until now tool changes were off and `T0` to `T3` missing until the owner edited `printer.cfg`, so a new owner couldn't start any print. Now the guided run on the Calibration page checks this printer's docks and tries every tool once, and with that they are on. Before it, a print stops before anything moves and says what to do. A printer with `enable: True` in `printer.cfg` stays as it is.

- **the four boards get Kiln's firmware by themselves.** Until now an owner would have had to write it by hand, so a printer that came from Flashforge's system couldn't print. Kiln OS now checks the boards at every start and updates them before Klipper starts. Right after an install the screen asks once to switch the printer off and on. Flashforge's own board update is prepared before the first write, so that its system puts its firmware back when it starts again. Both ways were tried on one Creator 5 Pro.

- **Return to Flashforge firmware** works as on the AD5X: Settings > System on the touch screen restarts into the recovery OS, which puts Flashforge's system back and prepares its board update. Then switch the printer off and on. Boot into recovery is there too. Tried on one Creator 5 Pro: Flashforge's system wrote its firmware back to all four boards. Don't switch the printer off while it does that.

- **an install stick.** `tools/make_install_stick.sh --printer creator5` makes it. It also installs Kiln OS again on a printer that went back to Flashforge's firmware, which the installer refused before. That case was tried on one Creator 5 Pro; a first install with it on a printer that never had Kiln OS wasn't yet.

- **the main board's firmware has a version of its own** that changes with the motor control. Two different files had the same version before.

## In v1.3.1-rc9's source

- **an easier first setup, all in one run.** Where the alignment bowl and the tool change are switched on, the setup's calibration measures all four nozzles on the bowl instead of asking for the paper test, corrects the motors' ripple (can be skipped), then does the bed mesh and the input shaper. Elsewhere it does the mesh and the shaper and names the Z offset page for the nozzles. The Calibration page shows each of them as done, with its date, and Guided calibration there runs the same way. At the end it suggests pressure advance tuning for each kind of filament, and the result says where to enter it in OrcaSlicer.

- **Change filament, step by step.** Change on the Filament page (or `KILN_CHANGE_FILAMENT T=`) takes you through it: the toolhead off its dock, the old filament cut and freed with the lever on its side and pulled out, the new one pushed in, the toolhead back, then loaded and purged until only the new color comes out. The first purge runs at the hotter of the two materials' temperatures. A nozzle that is still hot cools down below 50 °C first, before the page asks you to take the toolhead off. The pages watch the dock and filament sensors: they go on by themselves, and say so when something isn't right yet. Not during a paused print, where the load and unload buttons stay. Tried on one Creator 5 Pro.

- **bed height or nozzle height: the screen says which one you change.** If every toolhead prints too high or too low, the bed height is off: the first-layer coach prints a few strips with any one toolhead, you pick the best, and Save moves all four together (`KILN_Z_OFFSET ALL=1 ADJUST=`). If only one toolhead is off, that is its nozzle height: the paper test changes that one alone, and the alignment bowl measures all of them again. Calibration, Z offset offers all three, and Print Tuning says whose offset it changes ("only T2"). Tried on the simulator, not yet on a printer.

- **the bed height guide, the Z offset page and the filament tutorial are in Russian too.** No Russian speaker has checked the texts yet; corrections are welcome. The guided runs still ask their questions in English.

- **the Z offset on the screen is your adjustment, not the toolhead's height.** It read about 2.9 mm during a print with nothing wrong. It now starts at 0.000 with every tool and shows only what was changed, and says that a tool change resets it.

- **a file that doesn't say which toolhead to use now asks you.** It was printed with whichever toolhead was on the carriage, while the screen said T0. The question comes up on the screen, in Fluidd and in Mainsail before the start macro heats or moves anything, with each toolhead's material and color. With filament in only one toolhead it uses that one without asking. Files sliced with Kiln's OrcaSlicer profiles name their toolhead and are not asked about.

- **a hot tool is wiped before it goes back to the print.** With a pad set up beside the purge spot, a tool preheated in its dock wipes there after the pick-up, without a purge, so what it oozed doesn't end up as specks in another color. `_KILN_TOOL_CHANGE`'s `wipe_hot` 0 turns it off. The OrcaSlicer profile now counts 20 s per tool change instead of 45: the estimate for a small four-color print was 16 minutes, and it took 10.

- **a dip in the build plate no longer stops a print.** The check that keeps a nozzle off the plate used one height everywhere, so a first layer in a spot the bed mesh found lower could be refused as "below the floor". It now follows the mesh there.

- **guided calibrations on the screen.** Calibration, Tool docks is for after the carriage was off: it finds how far the carriage moved, corrects the docks and tries every tool slowly. Z offset now offers cleaning the nozzles (each tool held in your hand), the paper test, or the alignment bowl under the build plate for all heights and, if you like, X/Y.

- **more on the Calibration page.** Nozzle X/Y measures each tool's sideways offset on the alignment bowl, and Motor ripple measures the X and Y motors again; both guide you step by step. The cold pull asks which nozzle to clean and has a PETG setting. Nozzle X/Y and Motor ripple were tried on one Creator 5 Pro, the cold pull's new steps not yet.

- **cleaning the nozzles is easier to find**: Clean on the Filament page and Clean the nozzles under Advanced open the guided run that heats each nozzle to wipe it; it was only on the Z offset page.

- **cleaning a nozzle notices the toolhead going back.** Put back in its dock while hot, its heater now goes off at once and the page asks whether the nozzle got clean; it used to stay hot until you answered. The page after it goes on by itself when the dock feels the toolhead.

- cleaning T0's nozzle no longer dates the nozzle heights and the tool docks as calibrated.

- pressure advance tuning prepares the toolhead you picked. The print start used to pick up and heat the one that was used last first.

- **the tools are T0 to T3 on every page of the screen**, as in the slicer and in Kiln's messages; some pages called them 1 to 4. Settings, Appearance can still change it.

- **a finished print says how to take it off**: under Print Complete the screen shows how warm the build plate still is and when to lift it, how the print comes loose, and to put the plate back. No extra tap.

- **the power supply's fan has its own speed and test button** in Settings, Printing on the screen, beside the board fan's.
