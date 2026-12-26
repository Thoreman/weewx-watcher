# Design (approved 2026-12-26)

**Why:** WeeWX does not say when an extension is out of date, so old code stays in use unnoticed.

**Goals:** check once a week; report update available / up to date / switched off / could not check;
always log; message by Telegram once per new version of anything, switched off or not, with a command
to copy, and one reminder after a month. Installable by any WeeWX 5 user.

**Never:** install or change an extension; guess a version; delay weather data; log the Telegram token.

**Approaches**
- WeeWX extension that checks in the background (chosen): one command to install, works on any station.
- Separate script and timer: simpler, but each system schedules it differently.
- Build on weewx-packages: it checks its own copies of extensions, not the authors' versions, and is experimental.

**How:** installers are read as text, never run (some print or change things when loaded). Where an
installer's version is known to be unreliable, the version in the module itself wins. The latest
version is the highest stable one among the GitHub release and tags or, without a release, the
repository's install.py. Test versions are ignored.

**Later:** ntfy, email.
