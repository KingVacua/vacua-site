# Godot web export slot

This folder is the build output slot for the Godot 4 web export. Git ignores
everything here except this README.

`python scripts/game_build.py` fills this folder. When a complete export is
present, the site serves it at `/game/play/`. When it is empty, `/game/play/`
shows the browser loading page, every export asset path answers with the normal
404 page, and the public `/game` page stays under construction.

Do not commit the exported files or edit them by hand.
