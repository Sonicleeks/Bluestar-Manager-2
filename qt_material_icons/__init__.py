# Bundled subset of qt-material-icons 0.5.2 by Beat Reichenbach (MIT, see LICENSE in this folder),
# https://github.com/beatreichenbach/qt-material-icons
# Only the icon classes are included; the app's icons ship as SVG files in bluestar/ui/icons
# (extracted from the package's rounded/24px resources) and are loaded with SVGIcon.
from ._icon import MaterialIcon, SVGIcon

__all__ = ['MaterialIcon', 'SVGIcon']

__version__ = '0.5.2'
