"""Installer for updatecheck. Copyright (C) 2026 Thoreman. GPLv3."""
from weecfg.extension import ExtensionInstaller


def loader():
    return UpdateCheckInstaller()


class UpdateCheckInstaller(ExtensionInstaller):
    def __init__(self):
        super().__init__(
            version='0.1.0',
            name='updatecheck',
            description='Says when WeeWX or an installed extension has a newer version.',
            author='Thoreman',
            report_services='user.updatecheck.UpdateCheck',
            config={'UpdateCheck': {'enable': 'true', 'interval_days': '7', 'ignore': '',
                                    'extensions': {}, 'notes': {}}},
            files=[('bin/user', ['bin/user/updatecheck.py'])])
