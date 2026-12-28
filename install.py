"""Installer for watcher. Copyright (C) 2026 Thoreman. GPLv3."""
from weecfg.extension import ExtensionInstaller

UPDATE_SOURCE = 'github:Thoreman/weewx-watcher'


def loader():
    return WatcherInstaller()


class WatcherInstaller(ExtensionInstaller):
    def __init__(self):
        super().__init__(
            version='0.5.0',
            name='watcher',
            description='Says when WeeWX or an extension has a newer version or keeps failing.',
            author='Thoreman',
            report_services='user.watcher.Watcher',
            config={'Watcher': {'enable': 'true', 'interval_days': '7', 'remind_days': '30', 'ignore': '',
                                    'errors': {'enable': 'false', 'after': '10', 'ignore': ''},
                                'sensors': {'enable': 'false', 'quiet_minutes': '60', 'ignore': '', 'also': ''},
                                    'extensions': {}, 'notes': {}}},
            files=[('bin/user', ['bin/user/watcher.py'])])
