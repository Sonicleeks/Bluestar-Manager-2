"""A headless stand-in for PySide6, used only to smoke-test UI code paths.

It draws nothing. Widgets accept any call; the handful of things the app's logic
depends on (text, checked state, combo boxes, tree items, signals, cross-thread
signal delivery) behave like Qt so pages and actions can run end to end.
"""
import sys
import threading
import types

_pending: list = []          # signals emitted from worker threads, delivered by drain()
_main = threading.main_thread()


def drain() -> int:
    n = 0
    while _pending:
        fns, args = _pending.pop(0)
        for fn in list(fns):
            fn(*args)
        n += 1
    return n


class _Any:
    """Accepts any call/attribute; numbers behave like 0, truthiness is False."""

    def __call__(self, *a, **k):
        return _Any()

    def __getattr__(self, n):
        if n.startswith("__") and n.endswith("__"):
            raise AttributeError(n)
        return _Any()

    def __iter__(self):
        return iter(())

    def __bool__(self):
        return False

    def __len__(self):
        return 0

    def __getitem__(self, k):
        return _Any()

    def __str__(self):
        return ""

    def __int__(self):
        return 0

    def __float__(self):
        return 0.0

    def __index__(self):
        return 0

    def __or__(self, o):
        return self

    __ror__ = __and__ = __rand__ = __or__

    def __invert__(self):
        return self

    def _num(self, *a):
        return 0

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _num
    __floordiv__ = __rfloordiv__ = __mod__ = __pow__ = __neg__ = _num

    def __lt__(self, o):
        return False

    __gt__ = __le__ = __ge__ = __lt__


class _Const(_Any):
    def __init__(self, name):
        self._name = name

    def __repr__(self):
        return f"<{self._name}>"

    def __getattr__(self, n):
        if n.startswith("__") and n.endswith("__"):
            raise AttributeError(n)
        return _const(f"{self._name}.{n}")

    def __call__(self, *a, **k):
        return self


_consts: dict = {}


def _const(name):
    if name not in _consts:
        _consts[name] = _Const(name)
    return _consts[name]


class _NamespaceMeta(type):
    def __getattr__(cls, n):
        if n.startswith("__") and n.endswith("__"):
            raise AttributeError(n)
        return _const(f"{cls.__name__}.{n}")


# --------------------------------------------------------------------------- #
# signals
# --------------------------------------------------------------------------- #
class _Bound:
    def __init__(self):
        self.fns = []

    def connect(self, fn, *a):
        self.fns.append(fn)

    def disconnect(self, *a):
        self.fns.clear()

    def emit(self, *args):
        if threading.current_thread() is not _main:
            _pending.append((list(self.fns), args))
        else:
            for fn in list(self.fns):
                fn(*args)


class Signal:
    def __init__(self, *types, **kw):
        self.name = None

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, obj, owner):
        if obj is None:
            return self
        key = f"_sig_{self.name}"
        if key not in obj.__dict__:
            obj.__dict__[key] = _Bound()
        return obj.__dict__[key]


def Slot(*a, **k):
    return lambda fn: fn


def Property(*a, **k):
    return lambda fget: property(fget)


# --------------------------------------------------------------------------- #
# base object / widget
# --------------------------------------------------------------------------- #
class QObject(metaclass=_NamespaceMeta):
    def __init__(self, *a, **k):
        self.__dict__.setdefault("_text", "")
        self.__dict__.setdefault("_checked", False)
        self.__dict__.setdefault("_enabled", True)
        self.__dict__.setdefault("_visible", True)
        for name, val in k.items():  # e.g. activated=fn
            sig = getattr(self, name, None)
            if isinstance(sig, _Bound):
                sig.connect(val)

    def __getattr__(self, n):
        if n.startswith("__") and n.endswith("__"):
            raise AttributeError(n)
        if n in ("clicked", "toggled", "textChanged", "returnPressed", "valueChanged", "sliderReleased",
                 "currentIndexChanged", "activated", "itemChanged", "itemDoubleClicked", "timeout",
                 "customContextMenuRequested", "finished", "destroyed"):
            b = _Bound()
            self.__dict__[n] = b
            return b
        return _Any()

    # text / state
    def setText(self, t):
        self._text = "" if t is None else str(t)
        if "textChanged" in self.__dict__:
            self.__dict__["textChanged"].emit(self._text)

    def text(self):
        return self._text

    def setChecked(self, v):
        self._checked = bool(v)

    def isChecked(self):
        return self._checked

    def setEnabled(self, v):
        self._enabled = bool(v)

    def isEnabled(self):
        return self._enabled

    def setVisible(self, v):
        self._visible = bool(v)

    def isVisible(self):
        return self._visible

    def width(self):
        return 1100

    def height(self):
        return 36

    def blockSignals(self, v):
        return False


class QWidget(QObject):
    pass


class QLineEdit(QWidget):
    pass


class QComboBox(QWidget):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._items = []
        self._idx = -1

    def addItem(self, text, data=None):
        self._items.append((text, data))
        if self._idx < 0:
            self._idx = 0

    def addItems(self, items):
        for t in items:
            self.addItem(t)

    def clear(self):
        self._items, self._idx = [], -1

    def findData(self, d):
        return next((i for i, (_t, dd) in enumerate(self._items) if dd == d), -1)

    def setCurrentIndex(self, i):
        self._idx = i if 0 <= i < len(self._items) else (-1 if not self._items else 0)

    def currentIndex(self):
        return self._idx

    def currentData(self):
        return self._items[self._idx][1] if 0 <= self._idx < len(self._items) else None

    def currentText(self):
        return self._items[self._idx][0] if 0 <= self._idx < len(self._items) else ""

    def setCurrentText(self, t):
        for i, (tt, _d) in enumerate(self._items):
            if tt == t:
                self._idx = i


class QTreeWidgetItem:
    def __init__(self, cols=()):
        self.cols = list(cols)
        self.data_ = {}
        self.check = {}
        self.selected = False

    def setData(self, col, role, value):
        self.data_[(col, role)] = value

    def data(self, col, role):
        return self.data_.get((col, role))

    def text(self, col):
        return self.cols[col] if col < len(self.cols) else ""

    def setFlags(self, f):
        pass

    def flags(self):
        return _Any()

    def setCheckState(self, col, state):
        self.check[col] = state

    def checkState(self, col):
        return self.check.get(col)

    def setSelected(self, v):
        self.selected = bool(v)

    def setText(self, col, text):
        while len(self.cols) <= col:
            self.cols.append("")
        self.cols[col] = text

    def addChild(self, it):
        self.__dict__.setdefault("children", []).append(it)

    def setToolTip(self, col, text):
        pass

    def setIcon(self, col, ic):
        self.__dict__.setdefault("icons", {})[col] = ic

    def isSelected(self):
        return self.selected

    def setForeground(self, *a):
        pass


class QTreeWidget(QWidget):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.rows = []

    def clear(self):
        self.rows = []

    def addTopLevelItem(self, it):
        self.rows.append(it)

    def topLevelItem(self, i):
        return self.rows[i]

    def topLevelItemCount(self):
        return len(self.rows)

    def selectedItems(self):
        return [r for r in self.rows if r.selected]

    def clearSelection(self):
        for r in self.rows:
            r.selected = False

    def itemAt(self, pos):
        return self.rows[0] if self.rows else None


class QFileDialog(QWidget):
    @staticmethod
    def getOpenFileName(*a, **k):
        return "", ""

    @staticmethod
    def getOpenFileNames(*a, **k):
        return [], ""

    @staticmethod
    def getSaveFileName(*a, **k):
        return "", ""

    @staticmethod
    def getExistingDirectory(*a, **k):
        return ""


class QInputDialog(QWidget):
    @staticmethod
    def getText(*a, **k):
        return "", False


errors: list = []


class QMessageBox(QWidget):
    @staticmethod
    def critical(*a, **k):
        errors.append(a)

    @staticmethod
    def warning(*a, **k):
        pass

    @staticmethod
    def information(*a, **k):
        pass


class QTimer(QObject):
    @staticmethod
    def singleShot(ms, fn):
        fn()


class QApplication(QObject):
    _inst = None

    @classmethod
    def instance(cls):
        if cls._inst is None:
            cls._inst = QApplication()
        return cls._inst


def _module(name, explicit: dict):
    m = types.ModuleType(name)
    m.__dict__.update(explicit)
    classes: dict = {}

    def __getattr__(attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        if attr not in classes:
            classes[attr] = _NamespaceMeta(attr, (QWidget,), {})
        return classes[attr]

    m.__getattr__ = __getattr__
    return m


def install() -> None:
    core = _module("PySide6.QtCore", dict(Signal=Signal, Slot=Slot, Property=Property, QObject=QObject,
                                          QTimer=QTimer))
    gui = _module("PySide6.QtGui", {})
    widgets = _module("PySide6.QtWidgets", dict(QWidget=QWidget, QLineEdit=QLineEdit, QComboBox=QComboBox,
                                                QTreeWidget=QTreeWidget, QTreeWidgetItem=QTreeWidgetItem,
                                                QFileDialog=QFileDialog, QInputDialog=QInputDialog,
                                                QMessageBox=QMessageBox, QApplication=QApplication))
    pkg = types.ModuleType("PySide6")
    pkg.__path__ = []
    pkg.QtCore, pkg.QtGui, pkg.QtWidgets = core, gui, widgets
    sys.modules.update({"PySide6": pkg, "PySide6.QtCore": core, "PySide6.QtGui": gui, "PySide6.QtWidgets": widgets})
