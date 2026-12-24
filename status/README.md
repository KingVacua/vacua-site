# Status snapshots

`main` is protected, so a token push cannot update snapshots there. The heal workflow writes its cooldown status snapshot to the unprotected `status` branch, never to `main`:

- [status/heal.json](https://raw.githubusercontent.com/KingVacua/vacua-site/status/status/heal.json)
