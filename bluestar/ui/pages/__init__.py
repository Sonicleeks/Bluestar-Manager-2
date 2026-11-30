"""Routes (port of apps/app-frontend/src/routes.js)."""
from .browse import BrowsePage
from .css import CssPage
from .home import HomePage
from .instance import InstancePage
from .library import LibraryPage
from .motionlab import MotionLabPage
from .project import ProjectPage
from .animswap import AnimSwapPage
from .settings import SettingsPage
from .text_changer import TextChangerPage
from .uasset_editor import UAssetEditorPage

PAGES = {
    "home": HomePage,
    "browse": BrowsePage,
    "project": ProjectPage,
    "library": LibraryPage,
    "instance": InstancePage,
    "settings": SettingsPage,
    "uasset": UAssetEditorPage,
    "animswap": AnimSwapPage,
    "text": TextChangerPage,
    "motionlab": MotionLabPage,
    "css": CssPage,
}
