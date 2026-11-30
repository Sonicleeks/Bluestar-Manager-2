"""Sonic Racing: CrossWorlds extras that follow Blue Star Manager's mod format.

Blue Star Manager (https://github.com/Red1Fouad/Crossworlds-mod-manager-RED1) is the community's CrossWorlds
mod manager. Its repository has no licence, so none of its code is used here: the *file formats* it defines
(mod.ini, desc.ini, the text-change .json files) are read and applied by original code that follows the
same rules, so a mod made for Blue Star behaves the same in this app.

- modini.py  mod.ini / desc.ini: metadata, [Config:Group] options, [Files] mapping, which files are on
- locres.py  Unreal .locres (localisation) read / write
- pak.py     minimal .pak (v11, uncompressed) writer + reader, for the merged text pak
- text.py    text-change .json formats, merging into the game's text, building !LocresMod_P.pak
"""
