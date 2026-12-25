"""Music releases for the /music page.

One entry per release. Plain words. No prices.
"""

from __future__ import annotations

RELEASES = [
    {
        "title": "Grasp",
        "artist": ".WannaApocalypse.",
        "kind": "single",
        "release_date": "2026-12-23",
        "note": "First single. Recorded and released December 2026.",
        "links": {
            "Spotify": "https://open.spotify.com/track/67iwvByqBnLRyAR9KmFHK6",
        },
    },
]

# Common aliases, in case callers use a different name for the list.
ENTRIES = RELEASES
ITEMS = RELEASES
DATA = RELEASES
MUSIC = RELEASES
MUSIC_DATA = RELEASES
RECORDS = RELEASES
