#!/usr/bin/python3
"""Install this Polychromatic fork for the current user; no system package edits."""
from pathlib import Path
import os
import shutil
import sys

source=Path(__file__).resolve().parent
target=Path.home()/'.local/share/polychromatic-custom'
launch=Path.home()/'.local/bin/polychromatic-controller'
desktop=Path.home()/'.local/share/applications/polychromatic.desktop'
backup=Path.home()/'.local/share/polychromatic-custom-backup'
backup.mkdir(parents=True,exist_ok=True)
tray_launcher=launch.with_name('polychromatic-tray-applet')
autostart=Path.home()/'.config/autostart/polychromatic-autostart.desktop'
system_autostart=Path('/etc/xdg/autostart/polychromatic-autostart.desktop')
for path, name in [(launch,'controller'),(desktop,'desktop'),(tray_launcher,'tray'),(autostart,'autostart')]:
    marker=backup/(name+'.checked')
    if not marker.exists():
        if path.exists(): shutil.copy2(path,backup/name)
        marker.touch()
target.mkdir(parents=True,exist_ok=True)
shutil.copytree(source/'polychromatic', target/'polychromatic', dirs_exist_ok=True,
                ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
for name in ['polychromatic-controller','polychromatic-input-trainer','README.md','UPSTREAM-COPYRIGHT']:
    shutil.copy2(source/name,target/name)
(target/'polychromatic-controller').chmod(0o755)
launch.parent.mkdir(parents=True,exist_ok=True)
# Paths use shlex quoting because HOME can contain spaces or shell metacharacters.
import shlex
# Use the installed distro tray/helper versions with our package beside them.
# The upstream tray otherwise resolves the controller to /usr/bin.
for component in ('tray-applet', 'helper'):
    binary = Path('/usr/bin') / ('polychromatic-' + component)
    shutil.copy2(binary, target / binary.name)
for executable in (launch, tray_launcher):
    executable.write_text('#!/bin/sh\nexec /usr/bin/python3 ' + shlex.quote(str(target / executable.name)) + ' "$@"\n')
    executable.chmod(0o755)

# Preserve the user's GNOME autostart settings, including Hidden=true.
if system_autostart.exists():
    contents = (autostart if autostart.exists() else system_autostart).read_text()
    contents = contents.replace('Exec=polychromatic-helper --autostart',
                                'Exec="' + str(target / 'polychromatic-helper') + '" --autostart')
    autostart.parent.mkdir(parents=True, exist_ok=True)
    autostart.write_text(contents)
desktop.parent.mkdir(parents=True,exist_ok=True)
s=Path('/usr/share/applications/polychromatic.desktop').read_text()
s=s.replace('Exec=polychromatic-controller','Exec="'+str(launch).replace('"','\\"')+'"')
s=s.replace('Actions=devices;effects;tray-applet;','Actions=devices;effects;assignments;macros;tray-applet;')
s=s.replace('Exec=polychromatic-tray-applet','Exec="'+str(tray_launcher)+'"')
s+='\n[Desktop Action assignments]\nName=Keys, Buttons & Macros\nExec="'+str(launch)+'" --open assignments\n'
s+='\n[Desktop Action macros]\nName=Create Macros\nExec="'+str(launch)+'" --open macros\n'
# Polychromatic 0.9.8 ships its Polish description with a duplicate key.
s=s.replace('GenericName[pl_PL]=Konfiguruj ', 'Comment[pl_PL]=Konfiguruj ')
desktop.write_text(s)
trainer = target / 'polychromatic-input-trainer'
trainer.chmod(0o755)
desktop.with_name('polychromatic-input-trainer.desktop').write_text(
    '[Desktop Entry]\nType=Application\nName=Polychromatic Input Trainer\n'
    f'Exec="{trainer}"\nIcon=polychromatic\nCategories=Settings;HardwareSettings;\n')
print('Installed:',target)
print('Launcher:',launch)
print('The normal Polychromatic app icon now opens the custom build.')

unit_dir = Path.home() / '.config/systemd/user'
unit_dir.mkdir(parents=True, exist_ok=True)
shutil.copy2(source / 'polychromatic-command-dial.service', unit_dir)

# Remove the retired sign-in implementation from previous in-place installs.
(target / 'polychromatic/controller/razer_account.py').unlink(missing_ok=True)
(target / 'polychromatic/controller/aether_capture.py').unlink(missing_ok=True)
for cache in (target / 'polychromatic/controller/__pycache__').glob('razer_account.*.pyc'):
    cache.unlink()
shutil.copy2(source / 'polychromatic-matter.service', unit_dir)
