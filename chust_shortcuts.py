"""Wayland global shortcuts through the desktop portal."""

from time import monotonic
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, Signal

PORTAL = "org.freedesktop.portal.Desktop"
ROOT = "/org/freedesktop/portal/desktop"
INTERFACE = "org.freedesktop.portal.GlobalShortcuts"
REQUEST = "org.freedesktop.portal.Request"
SESSION = "org.freedesktop.portal.Session"

ACTIONS = (
    ("switch-to-guide", "Toggle Chust between Auto and Guide", "CTRL+ALT+K"),
    ("toggle-bot", "Start or stop Chust", "CTRL+SHIFT+K"),
    ("toggle-hud", "Show or hide the Chust overlay", "CTRL+ALT+H"),
    ("compact-hud", "Expand or collapse Chust move history", "CTRL+ALT+J"),
)


class HudShortcuts(QObject):
    activated = Signal(str)
    bindings_changed = Signal(dict)
    status_changed = Signal(str)
    configuring = Signal(bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.bus = None
        self.session = None
        self.pending = False
        self.subscriptions = set()
        self.held: dict[str, float] = {}
        self.pump = QTimer(self)
        self.pump.setInterval(30)
        self.pump.timeout.connect(self.dispatch)

    def dispatch(self):
        context = self.glib.MainContext.default()
        for _ in range(16):
            if not context.iteration(False):
                break

    def configure(self):
        if self.pending:
            return
        try:
            from gi.repository import Gio, GLib
        except ImportError as error:
            self.setup_failed(error)
            return
        try:
            if self.bus is None:
                self.gio, self.glib = Gio, GLib
                self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                for name in ("Activated", "Deactivated", "ShortcutsChanged"):
                    self.subscribe(INTERFACE, name, ROOT, self.on_shortcut_signal)
                self.pump.start()
            if self.session:
                self.call(
                    "ConfigureShortcuts",
                    "(osa{sv})",
                    (self.session, "", {}),
                    on_error=lambda error: self.status_changed.emit(str(error)),
                )
                return
            self.pending = True
            self.configuring.emit(True)
            self.status_changed.emit("Waiting for desktop shortcut permission…")
            self.request(
                "CreateSession", "(a{sv})", (),
                self.session_created,
                session_handle_token=self.string("chust_" + uuid4().hex),
            )
        except (GLib.Error, RuntimeError) as error:
            self.setup_failed(error)

    def string(self, value):
        return self.glib.Variant("s", value)

    def subscribe(self, interface, signal, path, handler):
        subscription = self.bus.signal_subscribe(
            PORTAL, interface, signal, path, None,
            self.gio.DBusSignalFlags.NONE, handler,
        )
        self.subscriptions.add(subscription)
        return subscription

    def call(self, method, signature, args, *, on_error):
        def complete(bus, result):
            try:
                bus.call_finish(result)
            except self.glib.Error as error:
                on_error(error)

        self.bus.call(
            PORTAL, ROOT, INTERFACE, method, self.glib.Variant(signature, args),
            None, self.gio.DBusCallFlags.NONE, 10000, None, complete,
        )

    def request(self, method, signature, args, callback, **options):
        token = "chust_" + uuid4().hex
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{ROOT}/request/{sender}/{token}"

        def unsubscribe():
            if subscription in self.subscriptions:
                self.bus.signal_unsubscribe(subscription)
                self.subscriptions.remove(subscription)

        def response(_bus, _sender, _path, _interface, _signal, parameters):
            unsubscribe()
            code, results = parameters.unpack()
            if code == 0:
                callback(results)
            else:
                self.setup_failed("Shortcut setup was cancelled or denied.")

        def failed(error):
            unsubscribe()
            self.setup_failed(error)

        subscription = self.subscribe(REQUEST, "Response", path, response)
        self.call(
            method, signature, (*args, {"handle_token": self.string(token), **options}),
            on_error=failed,
        )

    def session_created(self, result):
        self.session = result.get("session_handle")
        if not self.session:
            self.setup_failed("The desktop did not open a shortcut session.")
            return
        self.subscribe(SESSION, "Closed", self.session, self.on_session_closed)
        shortcuts = [
            (key, {"description": self.string(description), "preferred_trigger": self.string(trigger)})
            for key, description, trigger in ACTIONS
        ]
        self.request("BindShortcuts", "(oa(sa{sv})sa{sv})", (self.session, shortcuts, ""), self.bound)

    def bound(self, result):
        self.pending = False
        self.configuring.emit(False)
        self.report_bindings(result.get("shortcuts", []))

    def report_bindings(self, shortcuts):
        bindings = {
            key: properties.get("trigger_description", "")
            for key, properties in shortcuts
        }
        self.bindings_changed.emit(bindings)
        self.status_changed.emit("Desktop shortcuts active" if any(bindings.values()) else "No desktop shortcuts assigned")

    def on_shortcut_signal(self, _bus, _sender, _path, _interface, name, parameters):
        session, data, *_ = parameters.unpack()
        if session != self.session:
            return
        if name == "Activated":
            now = monotonic()
            previous = self.held.get(data)
            self.held[data] = now
            # Recover if the compositor missed a release during a focus change.
            if previous is None or now - previous >= 0.75:
                self.activated.emit(data)
        elif name == "Deactivated":
            self.held.pop(data, None)
        else:
            self.report_bindings(data)

    def on_session_closed(self, _bus, _sender, path, _interface, _name, _parameters):
        if path == self.session:
            self.setup_failed("The desktop closed the shortcut session.")

    def setup_failed(self, error):
        self.close_session()
        self.pending = False
        self.configuring.emit(False)
        self.bindings_changed.emit({})
        self.status_changed.emit(str(error))

    def close_session(self):
        self.held.clear()
        session, self.session = self.session, None
        if session:
            self.bus.call(
                PORTAL, session, SESSION, "Close", None, None,
                self.gio.DBusCallFlags.NONE, 1000, None, None,
            )

    def close(self):
        self.close_session()
        self.pump.stop()
        if self.bus is not None:
            for subscription in self.subscriptions:
                self.bus.signal_unsubscribe(subscription)
            self.subscriptions.clear()
