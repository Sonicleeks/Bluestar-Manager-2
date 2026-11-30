"""Unreal Engine .uasset tools (a Python port of the parts of UAssetAPI / UAssetGUI the managers need).

- package.py   read / edit / write cooked .uasset + .uexp packages (header tables, raw export data)
- crc.py       the name-map hashes UE stores next to every name
- animswap.py  Sonic Racing: CrossWorlds Animation Blueprint swapper and its presets
- retoc.py     optional hand-off to retoc for packing into .utoc/.ucas/.pak
"""
from .package import UAsset, UAssetError, FName, ImportEntry, ExportEntry  # noqa: F401
