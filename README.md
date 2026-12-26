# weewx-updatecheck

Says when WeeWX or one of your installed extensions has a newer version. It checks once a week in the
background, writes the result to the WeeWX log, and can send you a Telegram message.

It never installs or changes anything. Read an extension's release notes before you update it.

Needs WeeWX 5 and Python 3.7 or later. Nothing else to install.

## Install

    weectl extension install weewx-updatecheck.zip
    sudo systemctl restart weewx

The first check runs with the next archive record.

## Check now

    sudo python3 /etc/weewx/bin/user/updatecheck.py

With a pip install, run `python ~/weewx-data/bin/user/updatecheck.py` in WeeWX's environment instead.

    Update available: windy 0.7 -> 0.8  https://github.com/matthewwall/weewx-windy
    Update available, but switched off here: Belchertown 1.3.1 -> 3.2.3  https://github.com/...
    Up to date: WeeWX 5.6.0, mqtt 0.24
    Could not check: Rtcr 0.3.7, not known where it is published

## Telegram

    sudo python3 /etc/weewx/bin/user/updatecheck.py --telegram-setup

It walks you through making a bot and connecting it. You get one message for each new version, and none
for extensions that are switched off. `--telegram-test` sends a test message. To stop messages, delete
`updatecheck-telegram.json` from your database folder (usually `/var/lib/weewx`). That file holds the
bot's token, so keep it private.

## Options, in weewx.conf

    [UpdateCheck]
        enable = true
        interval_days = 7
        ignore = name, another name
        [[extensions]]
            # where an extension is published, if updatecheck does not know
            my-extension = github:owner/repository
            other = zip:https://example.org/other.zip
        [[notes]]
            # shown with the update, as a reminder to yourself
            my-extension = I changed this one by hand

## For authors

Say where your extension is published with one line in its `install.py`, and updatecheck will use it:

    UPDATE_SOURCE = 'github:owner/repository'

## How it decides

- It finds where an extension is published from, in order: your `[[extensions]]`, the extension's own
  `UPDATE_SOURCE`, the list built into updatecheck, and a GitHub link in its installer if there is only one.
- Files copied into `bin/user` by hand are listed, as WeeWX has no record of them.
- Installers are read as text, never run.
- The latest version is the highest release or tag on GitHub. If there are no releases, the version in
  the repository's `install.py` counts too. Test versions (beta, rc) are ignored.
- If it cannot find out, it says so rather than guessing.
- It contacts GitHub (and Telegram, if you set it up), and sends nothing about your station.

GPLv3.
