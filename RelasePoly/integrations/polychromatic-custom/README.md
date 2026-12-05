# Polychromatic: Assignments integration

User-local fork of the installed Polychromatic 0.9.8, with an integrated Qt
Assignments tab. Input Remapper 2.2 provides evdev/uinput execution on Wayland.
This is a local customization, not an official Polychromatic release.

## Assignments

Open Polychromatic → Assignments. The device-first overview offers the
Basilisk V3 Pro 35K and BlackWidow V4 Pro in dark, green-accented device cards.
Choose a device to open its scalable, green-outlined top-down view. Click a
control, choose Key / mouse button, Shortcut, Macro or Disable, then Save
assignment and Apply. A compact key-mapping panel keeps the selected control,
action, and output together. The keyboard's volume roller is shown as a split
dial at the top right of the device.

The drawing includes standard keyboard keys, numpad, M1–M5, three side
buttons, command-dial press and directions, and volume-roller directions.
Mouse side and underside controls have labelled callouts. Key labels are
printed legends (J, 1, punctuation) and output selectors distinguish numpad
keys, e.g. `numpad 1`. US shifted symbols such as `)` are output as Shift+0.
The two printed symbols on a physical keyboard key share its input event.

For an unknown control, click **Identify**, press the physical control, then click **Use input** or press Shift + Enter. Inputs must be exposed by Linux. Fn and some onboard DPI or profile controls may be handled entirely by firmware.

### Other peripherals

Connect the device, click **Refresh devices**, select it under **Other peripherals** and choose **Learn and assign inputs**. Click **Learn input** for each key, button or supported wheel direction. Wait for listening to start, operate the control, confirm the input and give it a name. Learning the same input again updates its name. The trainer distinguishes physical interfaces and wheel directions. Continuous pointer movement and arbitrary joystick axes are outside the trainer's scope.

Choose a learned control and select its action. **Save and apply assignment** activates the profile. The diagram marks saved assignments with green dots. The learned list uses check marks. **Restore default and apply** clears a mapping. If you paused remapping to learn controls, use **Apply profile** to resume. Disable autoload and use **Stop** to restore normal input across reconnects.

## Macros

The separate **Macros** tab presents a named macro library beside its step
editor, using the same dark surfaces and green accents. Add Tap,
Press and hold, Release or Wait steps, choose keys by name, reorder steps,
or record a sequence. Recording includes the selected device and BlackWidow
keyboard and starts after two seconds. Click Stop recording to finish.
Key/button press and release timing is recorded; mouse movement and scrolling
are not recorded into macros. Input still reaches the desktop during recording.
Held keys receive explicit releases at the end.

Save the macro, select it under **My macros** in Assignments, then apply. Saving, renaming or deleting updates the picker and search results. Macro edits are
resolved the next time the associated profile is saved/applied; they do not
silently replace an already running sequence. Referenced macros cannot be
deleted until their assignments are removed.

## Profiles and storage

Native Input Remapper presets live under
`~/.config/input-remapper-2/presets/<device>/Polychromatic - <profile>.json`.
Visual-control and macro links are kept separately under
`~/.config/input-remapper-2/polychromatic/profile-metadata/` so native presets
remain loadable by Input Remapper. The named library is
`~/.config/input-remapper-2/polychromatic-macros.json`; control calibration is
`~/.config/input-remapper-2/polychromatic-controls.json`.

The autoload checkbox changes only the selected device's entry. Save profile
after toggling it. Autoload uses Input Remapper's installed login/reconnect
support. Profiles run on this Linux installation, not onboard. Existing
profiles remain editable, including older entries without visual-control links.
Stop is immediate; disable autoload and save to prevent a later automatic start.

Dial settings live in `~/.config/detent/config.toml` by default. Matter credentials live in `~/.local/share/polychromatic-matter/fabric`. Keep both private.

## Installation and rollback

Follow the [dependency and build guide](../../INSTALL.md) first. Run `/usr/bin/python3 install-user.py` from this directory to install/reinstall.
The source stays here; the installed copy lives in
`~/.local/share/polychromatic-custom`. A local executable and desktop-file
override route the normal application icon to it. System packages are unchanged.
Existing local launcher/desktop files, if any, are backed up once in
`~/.local/share/polychromatic-custom-backup`.

To return to stock, disable any optional user services you enabled with `systemctl --user disable --now polychromatic-command-dial.service polychromatic-matter.service`. Stop mappings in the Assignments tab and disable any enabled
autoload profiles, then close Polychromatic. Remove the local launcher
`~/.local/bin/polychromatic-controller` and the local desktop override
`~/.local/share/applications/polychromatic.desktop`. If the backup directory
contains `controller` or `desktop`, restore them to those respective paths.
Also remove the local `~/.local/bin/polychromatic-tray-applet` launcher and `~/.config/autostart/polychromatic-autostart.desktop` override, restoring the backups named `tray` and `autostart` if present.
Run `/usr/bin/polychromatic-controller` to open the stock app. Saved profiles
remain available in Input Remapper. Updates to the system Polychromatic package
do not automatically update this local fork.

## Validation

Run from the source directory:

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=. /usr/bin/python3 -m unittest discover -s tests -v
```

The suite covers preset storage, macro editing, device selection, learning and Matter controls. Hardware support varies by device and firmware.

## Provenance

Polychromatic upstream: https://github.com/polychromatic/polychromatic
Input Remapper upstream: https://github.com/sezanzeb/input-remapper
Polychromatic's original GPL notices and packaged copyright file are preserved.
See the [licence overview](../../LICENSE.md) for component terms.

### Device diagrams and rotary inputs (November 2026)

The BlackWidow diagram includes the supplied 118 physical control names and 121
separate assignment targets (including both Command Dial directions, its press,
and both roller directions). Use the searchable control selector or click the
product. Clockwise and counterclockwise use REL_HWHEEL +1 and -1 on input2,
verified with read-only captures on this keyboard. High-resolution duplicates
are not separate assignments. Roller directions use volume up/down events.
The public build draws diagrams locally from control coordinates.
Macros remain in their separate tab. This is a custom Linux editor, not complete
Synapse feature parity; firmware-only controls still require an exposed Linux
input event to be remapped.

### BlackWidow V4 Pro Command Dial

Open **Command Dial** to add up to eight profiles. Set the action and LED
color, then drag the profiles into your preferred order. A dial press advances
one profile, and Shift + press goes back. Edits save automatically.

The editor embeds Detent under its MIT license (see polychromatic/detent/UPSTREAM).
The input service uses evdev and uinput. On a fresh install, install the supplied
70-polychromatic-command-dial.rules under /etc/udev/rules.d and reload udev
rules before reconnecting the keyboard. Install this tree's OpenRazer daemon
for the setCommandDialColor endpoint. Run install-user.py, then run
`systemctl --user daemon-reload` and
`systemctl --user enable --now polychromatic-command-dial.service`.
The corresponding disable command is
`systemctl --user disable --now polychromatic-command-dial.service`.
On the BlackWidow V4 Pro, OpenRazer overlays the active profile color on the
dial cell of custom frames. With the dial indicator enabled, it also renders
the keyboard's built-in lighting styles in software.

### Razer Home

Run `./install-matter.sh` after `python3 install-user.py` to set up the private
Matter controller. Open Razer Home from the toolbar. For bars already on Wi-Fi,
open the commissioning window from an existing Matter controller, then enter
its temporary sharing code. The PC needs local IPv6 on the bars' network.
Pairing data is stored in the user's polychromatic-matter/fabric directory.

Select the bar endpoint to change its color and brightness. In the Effects tab,
create a sequence targeting **Razer Aether Light Bars**, or open an existing
sequence and choose **Play on Aether bars**. Select the endpoint and press
**Play**. Each frame is mixed to one color per selected endpoint. Network
playback samples the sequence at up to four updates per second and skips stale
frames when the device takes longer to respond. Playback runs in the controller
application until it finishes, is stopped, or the application exits.

Select a device in Razer Home and click **Gain control** before applying
lighting. **Release control** stops Polychromatic playback so Gamer Room can
change the light. **Off** stops playback, checks the reported power state and
falls back to zero brightness if needed. **Remove device** removes the bars
from this Matter controller after confirmation. The lighting picker contains
Wave, Static, Spectrum, Fire and Breathing. Wave previews the gradient and gives instructions for selecting onboard Wave on the bars.
