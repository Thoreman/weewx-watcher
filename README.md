# weewx-watcher

Watches over WeeWX: says when it or one of your extensions has a newer version and, if you switch that on,
when something keeps failing. It checks once a week in the
background, writes the result to the WeeWX log, and can send you a Telegram message.

Each update comes with a command to copy. Nothing is installed or changed until you run it. An update
replaces an extension's files, including any changes of your own, so read its release notes first.

Needs WeeWX 5 and Python 3.7 or later. Nothing else to install.

## Install

    weectl extension install weewx-watcher.zip
    sudo systemctl restart weewx

The first check runs with the next archive record.

## Check now

    sudo python3 /etc/weewx/bin/user/watcher.py

With a pip install, run `python ~/weewx-data/bin/user/watcher.py` in WeeWX's environment instead.

    Update available: windy 0.7 -> 0.8  https://github.com/matthewwall/weewx-windy
        sudo weectl extension install https://github.com/matthewwall/weewx-windy/archive/HEAD.zip
    Update available, but switched off here: Belchertown 1.3.1 -> 3.2.3  https://github.com/...
    Up to date: WeeWX 5.6.0, mqtt 0.24
    Could not check: Rtcr 0.3.7, not known where it is published

## Telegram

    sudo python3 /etc/weewx/bin/user/watcher.py --telegram-setup

It walks you through making a bot and connecting it. You get one message for each new version, one
reminder if you leave it for a month, and one warning if something cannot be reached for three weeks.
Extensions that are switched off are included, as their old code is still on your system. `--telegram-test` sends a test message. To stop messages, delete
`watcher-telegram.json` from your database folder (usually `/var/lib/weewx`). That file holds the
bot's token, so keep it private.

## Errors

Off by default. With Telegram connected, set `enable = true` under `[[errors]]` and restart WeeWX, and you
also get the errors that WeeWX and your extensions log.

- An error is sent once it has happened ten times within a day (`after`), so a brief failed
  download stays quiet. While it goes on you get one message a day, with a count.
- A serious error, such as one that stops WeeWX, is sent straight away if possible, but WeeWX may be gone before it is.
  This cannot replace something outside WeeWX that watches whether it is running.
- `ignore` takes parts of messages, or names from the log such as `user.windy`, separated by commas.
- Passwords and keys from `weewx.conf`, and all of a web address after the site's name, are left out.
  Other text is sent as it was logged, so an extension that logs something private in its own way can
  still reveal it to your chat.
- Only errors count, not warnings, and only those logged after Watcher has started.

## Sensors that go quiet

Off by default. Set `enable = true` under `[[sensors]]` and restart WeeWX. You get one message when a sensor
has sent nothing for an hour (`quiet_minutes`) and one when it is back. If no weather data arrives at all,
you get one message about the whole station. Both are also in the log, with or without Telegram.

- There is nothing to list. It watches what your station has reported regularly in the past week, by
  WeeWX's standard names, and writes to the log what that is. A new sensor joins after a day.
- Calculated values are left out, and so is wind direction, which is empty when it is calm.
  `ignore` leaves out more, and `also` adds sensors with names of their own.
- It notices missing readings only. Some stations repeat the last value, or send zero, for a lost sensor.
- Tested on real data from an Ecowitt station. For others it has only been tested with made-up data.

This is a small part of what [weewx-watchdog](https://github.com/dshanske/weewx-watchdog) does. Use that for
low batteries, stuck values, backup sensors or a heartbeat.

## Options, in weewx.conf

    [Watcher]
        enable = true
        interval_days = 7
        ignore = name, another name
        [[errors]]
            enable = false
            after = 10
            ignore = part of a message, user.windy
        [[sensors]]
            enable = false
            quiet_minutes = 60
            ignore = extraTemp3
            also = my_sensor
            [[[minutes]]]
                # longer for one that reports now and then
                soilMoist1 = 180
        [[extensions]]
            # where an extension is published, if Watcher does not know
            my-extension = github:owner/repository
            other = zip:https://example.org/other.zip
        [[notes]]
            # shown instead of the command, so that you do not overwrite your own changes
            my-extension = I changed this one by hand

The list built into Watcher covers WeeWX and 89 extensions. Others work too, see How it decides.

## For authors

Say where your extension is published with one line in its `install.py`, and Watcher will use it:

    UPDATE_SOURCE = 'github:owner/repository'

## How it decides

- It finds where an extension is published from, in order: your `[[extensions]]`, the extension's own
  `UPDATE_SOURCE`, the list built into Watcher, and a GitHub link in its installer if there is only one.
- Files copied into `bin/user` by hand are listed, as WeeWX has no record of them.
- Installers are read as text, never run.
- The latest version is the highest release or tag on GitHub. If there are no releases, the version in
  the repository's `install.py` counts too. Test versions (beta, rc) are ignored, unless there is nothing else.
- If it cannot find out, it says so rather than guessing. That includes authors who publish a new version
  but forget to raise the number in the installer, as WeeWX then records the old one.
- It contacts GitHub (and Telegram, if you set it up). Nothing about your station goes to GitHub.

GPLv3.
