"""The safe common invocation keeps Windows paths and argument boundaries intact."""
from pathlib import Path, PureWindowsPath
import unittest
from stack3d.blender import blender_command


class BlenderCommandTests(unittest.TestCase):
    def test_exact_arguments(self):
        exe = PureWindowsPath(r'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe')
        script = PureWindowsPath(r'C:\work folder\tool.py')
        args = (Path('input folder/file.glb'), Path('out file.json'), '--flag', 4)
        self.assertEqual(blender_command(exe, script, *args), [
            str(exe), '-b', '--factory-startup', '--disable-autoexec',
            '--python-exit-code', '1', '--python', str(script), '--',
            *(str(arg) for arg in args),
        ])

    def test_threads_before_script(self):
        self.assertEqual(blender_command('blender', 'tool.py', 'input', threads=4), [
            'blender', '-b', '--factory-startup', '--disable-autoexec', '--threads', '4',
            '--python-exit-code', '1', '--python', 'tool.py', '--', 'input',
        ])
