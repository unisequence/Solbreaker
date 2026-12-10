"""The terminal interface uses the same neutral compatibility caption as the GUI."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(importlib.util.find_spec('textual'), 'Install the TUI profile')
class TerminalTests(unittest.IsolatedAsyncioTestCase):
    async def test_switching_from_server_depot_to_full_depot_enables_preparation(self):
        from textual.widgets import Button, Input, Label
        from solbreaker.management import Settings
        from solbreaker.resource_source import BASE_HEADER
        from solbreaker.terminal import Terminal

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            full, server = root/'full', root/'server'
            for game in (full, server):
                game.mkdir()
                (game/'wotblitz.exe').touch()
            header = full/'Data'/BASE_HEADER
            header.parent.mkdir(parents=True)
            header.touch()
            config = root/'manager.json'
            Settings(game=str(server), state=str(root/'data'), client=str(root/'client')).save(config)
            app = Terminal(config)
            async with app.run_test(size=(120, 40)) as pilot:
                button = app.query_one('#prepare-client', Button)
                help_text = app.query_one('#client-depot-help', Label)
                self.assertTrue(button.disabled)
                self.assertTrue(help_text.display)
                field = app.query_one('#field-game', Input)
                field.value = '~solbreaker-nonexistent-user'
                await pilot.pause()
                self.assertFalse(button.disabled)
                field.value = str(full)
                await pilot.pause()
                self.assertFalse(button.disabled)
                self.assertFalse(help_text.display)

    async def test_compatible_build_is_visible_and_paths_use_neutral_labels(self):
        from textual.widgets import Label
        from solbreaker import __version__
        from solbreaker.build_info import COMPATIBILITY
        from solbreaker.management import Settings
        from solbreaker.terminal import Terminal
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root/'manager.json'
            Settings(state=str(root/'data'), client=str(root/'client')).save(config)
            app = Terminal(config)
            async with app.run_test(size=(120, 40)):
                self.assertEqual(app.title, f'Solbreaker {__version__}')
                self.assertEqual(app.sub_title, COMPATIBILITY)
                labels = [str(widget.content) for widget in app.query(Label)]
                self.assertIn('Папка совместимой сборки', labels)
