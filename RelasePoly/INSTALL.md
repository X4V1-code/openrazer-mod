# Build and setup

These commands target Ubuntu with APT, systemd and a graphical user session. Run them from the repository root in a directory without spaces. The development machine runs Ubuntu 26.04. The source and package builds were checked there. Installation on a fresh system remains untested.

## 1. Dependencies

Use the system Python so PyQt, D-Bus and Input Remapper share the distribution's modules. The integration imports Input Remapper internals. The development versions are Polychromatic **0.9.8** and Input Remapper **2.2.0**. Other versions can change paths or APIs.

| Component | Requirements |
| --- | --- |
| Build | GNU Make, C compiler and build tools, matching Linux headers, dpkg-dev, fakeroot, debhelper, dh-python, dh-dkms, Python 3 and setuptools. Older distributions may provide the DKMS helper in dkms itself. |
| Driver | Linux USB HID, DKMS, udev, kernel module loading and the plugdev group. Secure Boot requires a trusted module signature. |
| Daemon and client | Session D-Bus, GLib introspection, dbus-python, PyGObject, pyudev, daemonize, setproctitle and NumPy. Notifications use libnotify-bin. Legacy desktop actions use xautomation and xdg-utils. The package manager resolves the [Debian dependencies](debian/control). |
| Desktop | Python 3.11+ for tomllib, system Polychromatic including its shared data, helper, desktop file and tray applet, PyQt6 with SVG and WebEngine, Qt tools, Requests, Pillow, NumPy, colour, colorama and setproctitle. |
| Assignments and macros | Input Remapper daemon, Python bindings and their distribution dependencies including evdev, PyGObject, pydbus, psutil and Pydantic. The kernel must provide uinput. Capture requires read access to the relevant input nodes. |
| Optional Command Dial | systemd user services, busctl, session D-Bus, evdev and uinput access. Notifications use notify-send. The alternative OpenRGB backend needs an OpenRGB SDK server and openrgb-python. |
| Optional mute indicator | GNOME Shell Gvc 1.0 and GIRepository 3.0 introspection, with a working desktop audio sink. The desktop handles the actual mute action. |
| Optional Matter | Linux x86-64 or ARM64, systemd user services, local IPv6 and multicast discovery, an existing Matter network, internet access for setup, curl, CA certificates, tar, xz, awk and coreutils. The installer fetches Node 24.22.3 with npm, matter-server 1.6.0 and ws 8.23.0. |
| Tests | Python unittest, the desktop dependencies and Qt's offscreen platform plugin. Isolated D-Bus checks use dbus-run-session. |

Make sure APT offers the compatible desktop packages. If Polychromatic is unavailable, configure the project's Ubuntu package source first. [Polychromatic downloads](https://polychromatic.app/download/)

```sh
sudo apt update
apt-cache policy polychromatic input-remapper
sudo apt install build-essential dpkg-dev fakeroot debhelper dh-python dh-dkms dkms \
  "linux-headers-$(uname -r)" python3-setuptools python3-dev \
  polychromatic input-remapper python3-inputremapper python3-evdev \
  python3-pil python3-numpy python3-dbus python3-gi python3-requests \
  python3-pyqt6 python3-pyqt6.qtsvg python3-pyqt6.qtwebengine \
  python3-setproctitle python3-colorama python3-colour xdg-utils
```

## 2. Build matching OpenRazer packages

Start from a fresh source export so the packaging step sees only source files. This builds local replacements for the distribution's OpenRazer packages. The version is shared with upstream 3.12.1, so explicitly reinstall the local files. Check the proposed package changes before accepting. Later distribution upgrades may replace the custom build.

```sh
dpkg-checkbuilddeps
dpkg-buildpackage -us -uc -b
sudo apt install --reinstall ../openrazer-driver-dkms_3.12.1_all.deb \
  ../openrazer-daemon_3.12.1_all.deb ../python3-openrazer_3.12.1_all.deb \
  ../openrazer-meta_3.12.1_all.deb
sudo gpasswd -a "$USER" plugdev
sudo systemctl enable --now input-remapper-daemon.service
dkms status
```

Reboot to load the matching modules and group membership. Complete any requested Secure Boot key enrolment. Check the user daemon with `systemctl --user status openrazer-daemon.service`. A previous development override such as a custom PYTHONPATH can shadow the packaged daemon.

## 3. Install the desktop integration

Close Polychromatic. Run the installer as your desktop user. It copies the fork under your home directory, installs launcher overrides and user service files, and backs up existing launchers once. Keep the system Polychromatic package installed for its assets and helpers.

```sh
cd integrations/polychromatic-custom
/usr/bin/python3 install-user.py
systemctl --user daemon-reload
"$HOME/.local/bin/polychromatic-controller" --open assignments
```

The commands below assume you are still in this integration directory. For assignments, verify the device appears and try a simple mapping. If capture reports a permission error, check the active session's access to that device's event nodes. Prefer device-specific permissions. Membership in the input group grants broad access to other keyboards.

### Optional BlackWidow Command Dial

The included rule grants the active seat access to uinput and the forwarded BlackWidow input. Access to uinput allows synthetic keyboard and mouse events. Install it for trusted local sessions.

```sh
sudo install -m 644 70-polychromatic-command-dial.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo modprobe uinput
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
systemctl --user enable --now polychromatic-command-dial.service
```

Reconnect the keyboard and reapply its mappings. Open **Command Dial** to choose actions and colours. Check service logs with `journalctl --user -u polychromatic-command-dial.service`.

### Optional Aether lighting

```sh
sudo apt install curl ca-certificates tar xz-utils
./install-matter.sh
```

Open **Razer Home → Add device**. For an already paired device, open a fresh sharing window in its existing Matter app. Enter that temporary code locally. If discovery picks the wrong interface on a multi-network PC, use `systemctl --user edit polychromatic-matter.service` to set `Environment=PRIMARY_INTERFACE=YOUR_INTERFACE` under `[Service]`, substitute your LAN interface and restart the service.

## Tests and rollback

From the repository root, run the following without installing the fork.

```sh
PYTHONPATH=daemon:pylib /usr/bin/python3 -m unittest discover -s daemon/tests
cd integrations/polychromatic-custom
QT_QPA_PLATFORM=offscreen PYTHONPATH=.:../../pylib /usr/bin/python3 -m unittest discover -s tests
```

For desktop rollback, follow the [launcher restoration steps](integrations/polychromatic-custom/README.md#installation-and-rollback). Remove the optional dial rule if you installed it, reload udev rules and reconnect. To roll back the driver, reinstall the matching distribution OpenRazer packages together and reboot. Keep backups of your profiles and Matter fabric before removing local application data.
