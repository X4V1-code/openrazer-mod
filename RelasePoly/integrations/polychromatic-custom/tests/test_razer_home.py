import unittest

from polychromatic.controller.razer_home import color_commands, endpoints, sequence_colors


class AetherTest(unittest.TestCase):
    def test_only_supported_bar_endpoints(self):
        attrs = {'0/40/3': 'Razer Aether Standing Light Bars', '1/29/1': [6,8,768],
                 '1/768/65532': 9, '2/768/65532': 16}
        bars = list(endpoints([{'node_id': 3, 'attributes': attrs}]))
        self.assertEqual([value for _, value in bars], [(3, 1, 9)])
        attrs['0/40/3'] = 'Other lamp'
        self.assertEqual(list(endpoints([{'node_id': 3, 'attributes': attrs}])), [])

    def test_brightness_and_color_capabilities(self):
        self.assertEqual(color_commands((0,0,0), 100, 1), [(6, 'Off', {})])
        commands = color_commands((0,255,0), 50, 1)
        self.assertEqual(commands[0][2]['level'], 127)
        self.assertEqual(commands[1][2]['hue'], 85)
        self.assertEqual(color_commands((255,0,0),100,8)[1][1], 'MoveToColor')

    def test_sequence_mix_and_black_frame(self):
        sequence = {'frames':[{'0':{'0':'#ff0000','1':'#0000ff'}},{}], 'fps':10}
        self.assertEqual(sequence_colors(sequence), [(128,0,128),(0,0,0)])


class ControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from polychromatic.controller.razer_home import RazerHome
        self.home = RazerHome(None)
        self.home.ready = True
        self.home.bars.addItem('Test bars', (123456, 1, 1))

    def tearDown(self):
        self.home.release_control()
        self.home.deleteLater()

    def test_picker_and_ownership(self):
        picker = self.home.presets
        self.assertEqual([picker.itemText(i) for i in range(picker.count())],
                         ['Wave', 'Static', 'Spectrum', 'Fire', 'Breathing'])
        self.home.gain_control()
        self.assertTrue(self.home.off_btn.isEnabled())
        self.home.play()
        self.home.release_control()
        self.assertFalse(self.home.playing)
        self.assertFalse(self.home.off_btn.isEnabled())

    def test_off_interrupts_playback_with_frame_in_flight(self):
        self.home.gain_control()
        self.home.play()
        self.home.pending = ('1', lambda _:None, 0, 'device_command')
        self.home.off()
        self.assertTrue(self.home.off_requested)
        self.assertFalse(self.home.playing)
