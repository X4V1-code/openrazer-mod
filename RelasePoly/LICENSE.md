# Licences and attribution

This repository combines separately licensed components. File-specific notices and the licence texts below govern their respective files. Keep these notices with redistributed copies.

| Component | Terms and attribution |
| --- | --- |
| OpenRazer driver, daemon and Python library, including the dock changes | [GPL version 2 or later](LICENSES/GPL-2.0-or-later.txt). See [OpenRazer copyright](debian/copyright) and the source headers. The dock work adapts contributions by karaktaka and mekwall. [Patch provenance](patches/README-mouse-dock-pro.md) |
| OpenRazer logo | Luke Horwell, [CC BY-SA 4.0](LICENSES/CC-BY-SA-4.0.txt). See the accompanying notices in the logo directory. |
| Polychromatic 0.9.8 and the custom desktop integration | [GPL version 3 or later](LICENSES/GPL-3.0-or-later.txt), subject to individual notices. The [packaged credits](integrations/polychromatic-custom/UPSTREAM-COPYRIGHT) include Luke Horwell, Terry Cain and other upstream contributors. They also describe data files provided separately by the system package. |
| Embedded Detent Command Dial implementation | Dustin Widmann, [MIT licence and copyright](integrations/polychromatic-custom/polychromatic/detent/LICENSE). [Upstream reference](integrations/polychromatic-custom/polychromatic/detent/UPSTREAM) |
| Device diagrams and icons | See [artwork notes](integrations/polychromatic-custom/polychromatic/controller/assets/README.md). |

## Modifications

This December 2026 source snapshot adapts OpenRazer for docked mouse discovery, polling controls and keyboard lighting. It extends Polychromatic with assignments, input learning, macro editing, Command Dial integration, device diagrams and local Matter controls. The bundled Detent code is adapted for the integrated editor and service. Retain the upstream copyright notices and identify further modifications when redistributing.

The system Polychromatic resources, Input Remapper, Node.js, Matter server and other separately installed dependencies retain their own licences. The public source archive excludes local product photos, screenshots, package builds, recordings and Matter credentials. If distributing binaries, provide corresponding source and the applicable licence notices for the components you distribute.

Product names identify compatible devices. This community fork is independent of Razer and the upstream projects.
