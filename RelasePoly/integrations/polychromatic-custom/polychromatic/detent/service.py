"""Session D-Bus service: runtime state and control for GUIs and scripts.

    busctl --user introspect org.detent /org/detent
    busctl --user call org.detent /org/detent org.detent.Daemon1 \
        SetMode s "Zoom"
    busctl --user monitor org.detent    # watch ModeChanged

Interface org.detent.Daemon1:
    methods    SetMode(s), CycleMode(i), Reload()
    properties CurrentMode (s), Modes (as), Version (s), ConfigPath (s)
    signal     ModeChanged(s name, i index)

The service runs a GLib main loop on its own thread. Inbound calls are
validated against a mirror of the daemon's state and enqueued; the daemon
executes them on its event-loop tick (input and D-Bus never share
threads). Outbound updates go daemon -> publish() -> GLib.idle_add ->
signal, the documented thread-safe entry into GLib.

Requires dbus-python and PyGObject; without them (or without a session
bus) the daemon simply runs without the service.
"""
import threading

from . import __version__

BUS_NAME = "org.detent"
OBJECT_PATH = "/org/detent"
IFACE = "org.detent.Daemon1"


def start(daemon):
    """Return a running service, or None if unavailable (reason printed)."""
    try:
        import dbus
        import dbus.service
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib
    except ImportError as ex:
        print(f"D-Bus service unavailable ({ex.name} not installed); "
              f"running without org.detent", flush=True)
        return None

    bus = None
    try:
        mainloop = DBusGMainLoop()
        # A PRIVATE connection, deliberately: dbus.SessionBus() is a
        # process-wide singleton whose `mainloop` kwarg only applies to
        # whichever caller connects first — and the profiles extras worker
        # also uses the session bus, with blocking calls and no mainloop.
        # Separate connections give each thread exclusive ownership.
        bus = dbus.bus.BusConnection(dbus.bus.BUS_SESSION,
                                     mainloop=mainloop)
        name = dbus.service.BusName(BUS_NAME, bus, do_not_queue=True)
    except Exception as ex:
        if bus is not None:
            try:
                bus.close()
            except Exception:
                pass
        print(f"D-Bus service unavailable: {ex!r}; "
              f"running without org.detent", flush=True)
        return None

    class Daemon1(dbus.service.Object):
        def __init__(self):
            super().__init__(bus_name=name, object_path=OBJECT_PATH)
            self._lock = threading.Lock()
            # seed from the daemon (start() runs on the main thread before
            # daemon.run()): no window where SetMode knows zero modes
            self._modes = [m.name for m in daemon.modeset.modes]
            self._current = daemon.modeset.current.name
            self._index = daemon.modeset.index
            self._config_path = str(daemon.config_path or "")

        # -- inbound (GLib thread): validate against mirror, enqueue -------
        @dbus.service.method(IFACE, in_signature="s")
        def SetMode(self, mode_name):
            mode_name = str(mode_name)
            with self._lock:
                known = list(self._modes)
            if mode_name not in known:
                raise dbus.exceptions.DBusException(
                    f"unknown mode {mode_name!r}; known: {known}",
                    name=f"{IFACE}.UnknownMode")
            daemon.commands.put(("set_mode", mode_name))

        @dbus.service.method(IFACE, in_signature="i")
        def CycleMode(self, step):
            step = int(step)
            if step == 0:
                raise dbus.exceptions.DBusException(
                    "step must be non-zero", name=f"{IFACE}.BadStep")
            daemon.commands.put(("cycle", step))

        @dbus.service.method(IFACE)
        def Reload(self):
            daemon.commands.put(("reload", None))

        # -- org.freedesktop.DBus.Properties --------------------------------
        @dbus.service.method("org.freedesktop.DBus.Properties",
                             in_signature="ss", out_signature="v")
        def Get(self, interface, prop):
            prop = str(prop)  # no dbus.String repr in error text
            props = self.GetAll(interface)
            try:
                return props[prop]
            except KeyError:
                raise dbus.exceptions.DBusException(
                    f"no property {prop!r}",
                    name="org.freedesktop.DBus.Error.InvalidArgs")

        @dbus.service.method("org.freedesktop.DBus.Properties",
                             in_signature="s", out_signature="a{sv}")
        def GetAll(self, interface):
            if interface not in (IFACE, ""):
                raise dbus.exceptions.DBusException(
                    f"no interface {interface!r}",
                    name="org.freedesktop.DBus.Error.InvalidArgs")
            with self._lock:
                return {
                    "CurrentMode": self._current,
                    "Modes": dbus.Array(self._modes, signature="s"),
                    "Version": __version__,
                    "ConfigPath": self._config_path,
                }

        @dbus.service.signal("org.freedesktop.DBus.Properties",
                             signature="sa{sv}as")
        def PropertiesChanged(self, interface, changed, invalidated):
            pass

        # -- outbound --------------------------------------------------------
        @dbus.service.signal(IFACE, signature="si")
        def ModeChanged(self, mode_name, index):
            pass

        def update(self, modes, current, index):
            """Called on the GLib thread via idle_add."""
            with self._lock:
                self._modes = list(modes)
                self._current = current
                self._index = index
            self.ModeChanged(current, index)
            self.PropertiesChanged(
                IFACE,
                {"CurrentMode": current,
                 "Modes": dbus.Array(modes, signature="s")}, [])
            return False  # idle_add: run once

    obj = Daemon1()
    loop = GLib.MainLoop()
    thread = threading.Thread(target=loop.run, daemon=True,
                              name="detent-dbus-service")
    thread.start()

    class Service:
        def publish(self, modes, current, index):
            """Daemon-thread safe: marshal the update into the GLib loop."""
            GLib.idle_add(obj.update, list(modes), current, index)

        def stop(self):
            GLib.idle_add(loop.quit)
            thread.join(timeout=2)
            try:
                bus.close()
            except Exception:
                pass

    print(f"D-Bus service up: {BUS_NAME}", flush=True)
    return Service()
