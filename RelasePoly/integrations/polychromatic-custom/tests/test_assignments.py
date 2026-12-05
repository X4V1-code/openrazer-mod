import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
from polychromatic.controller.assignment_store import Store, validated_mapping, input_label, atomic_json

INPUT = [{'type':1, 'code':183, 'origin_hash':'1234567890abcdef1234567890abcdef'}]

class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)

    def test_roundtrip_native_preset(self):
        row = validated_mapping(INPUT, 'hold_keys(KEY_LEFTCTRL, KEY_C)', 'M1 copy')
        self.store.save('Keyboard', 'Work', [row])
        loaded = self.store.load('Keyboard', 'Work')
        self.assertEqual(loaded[0]['input_combination'], INPUT)
        self.assertEqual(self.store.profiles('Keyboard'), ['Work'])
        from inputremapper.configs.preset import Preset
        preset = Preset(str(self.store.path('Keyboard', 'Work')))
        preset.load()
        self.assertTrue(preset.is_valid())
        self.assertEqual(len(list(preset)), 1)

    def test_invalid_macro_does_not_replace_saved_file(self):
        row = validated_mapping(INPUT, 'KEY_A')
        self.store.save('Keyboard', 'Work', [row])
        row['output_symbol'] = 'nonexistent_action(bad)'
        with self.assertRaises(ValueError): self.store.save('Keyboard', 'Work', [row])
        self.assertEqual(self.store.load('Keyboard', 'Work')[0]['output_symbol'], 'KEY_A')

    def test_no_path_traversal(self):
        for name in ['../bad', '/', '..', '', 'x'*61]:
            with self.assertRaises(ValueError): self.store.path('Keyboard', name)

    def test_duplicate_input_rejected(self):
        row = validated_mapping(INPUT, 'KEY_A')
        with self.assertRaises(ValueError): self.store.save('Keyboard', 'Work', [row, row])

    def test_autoload_preserves_other_device(self):
        self.store.set_autoload('Other', 'Other profile', True)
        self.store.set_autoload('Keyboard', 'Work', True)
        self.store.set_autoload('Keyboard', 'Different', False)
        self.assertTrue(self.store.autoloaded('Keyboard', 'Work'))
        self.store.set_autoload('Keyboard', 'Work', False)
        self.assertTrue(self.store.autoloaded('Other', 'Other profile'))
        self.assertFalse(self.store.autoloaded('Keyboard', 'Work'))

    def test_wheel_directions_are_distinct(self):
        rows = [validated_mapping([{'type':2,'code':8,'origin_hash':INPUT[0]['origin_hash'], 'analog_threshold':v}], out)
                for v, out in [(1,'KEY_VOLUMEUP'),(-1,'KEY_VOLUMEDOWN')]]
        self.store.save('Mouse', 'Wheel', rows)
        self.assertEqual(len(self.store.load('Mouse','Wheel')), 2)

    def test_recorded_macro_is_valid(self):
        validated_mapping(INPUT, 'key_down(KEY_LEFTCTRL).\nwait(50).\nkey_down(KEY_C).\nkey_up(KEY_C).\nkey_up(KEY_LEFTCTRL)')

    def test_empty_profile_cannot_be_applied(self):
        with self.assertRaises(ValueError): self.store.apply(SimpleNamespace(name='Keyboard',key='Keyboard'), 'Default')

    def test_apply_and_stop_use_only_selected_group(self):
        self.store.save('Keyboard', 'Work', [validated_mapping(INPUT, 'KEY_A')])
        with patch.object(self.store, 'daemon') as daemon:
            self.store.apply(SimpleNamespace(name='Keyboard',key='Keyboard',paths=[]), 'Work')
            daemon.return_value.start_injecting.assert_called_once_with('Keyboard','Polychromatic - Work',timeout=5)
            self.store.stop(SimpleNamespace(key='Keyboard'))
            daemon.return_value.stop_injecting.assert_called_once_with('Keyboard',timeout=3)

    def test_apply_uses_calibrated_origin_for_legacy_keyboard_mapping(self):
        from evdev import ecodes as e
        from polychromatic.controller import assignment_store
        group=SimpleNamespace(name='Razer BlackWidow V4 Pro',key='Keyboard',paths=['event3','event4'])
        row=validated_mapping([{'type':e.EV_KEY,'code':e.KEY_SPACE}],'KEY_A')
        self.store.save(group.name,'Work',[row])
        atomic_json(self.store.root/'polychromatic-controls.json',
                    {'Keyboard':{'_keyboard_origin_hash':'input-one'}})
        devices=[Mock(phys='usb/keyboard/input0'),Mock(phys='usb/keyboard/input1')]
        for device in devices:device.capabilities.return_value={e.EV_KEY:[e.KEY_SPACE]}
        hashes={devices[0]:'input-zero',devices[1]:'input-one'}
        with patch.object(self.store,'daemon') as daemon, \
             patch.object(assignment_store.evdev,'InputDevice',side_effect=devices), \
             patch.object(assignment_store,'get_device_hash',side_effect=lambda dev:hashes[dev]):
            self.store.apply(group,'Work')
        self.assertEqual(self.store.load(group.name,'Work')[0]['input_combination'][0]['origin_hash'],'input-one')
        daemon.return_value.start_injecting.assert_called_once()

    def test_dock_repairs_automatic_button_and_wheel_routes_and_keeps_capture(self):
        from evdev import ecodes as e
        from polychromatic.controller import assignment_store
        group = SimpleNamespace(name='Razer Razer Mouse Dock Pro', key='Dock',
                                paths=['secondary', 'pointer'])
        secondary = Mock(phys='usb/device/input1')
        pointer = Mock(phys='usb/device/input0')
        caps = {e.EV_KEY: [e.BTN_RIGHT, e.BTN_EXTRA], e.EV_REL: [e.REL_WHEEL]}
        secondary.capabilities.return_value = caps
        pointer.capabilities.return_value = caps
        second_hash, pointer_hash = '1' * 32, '0' * 32
        hashes = {secondary: second_hash, pointer: pointer_hash}
        captured = [{'type': e.EV_KEY, 'code': e.BTN_EXTRA, 'origin_hash': second_hash}]
        rows = [
            dict(validated_mapping([{'type': e.EV_KEY, 'code': e.BTN_RIGHT,
                                     'origin_hash': second_hash}], 'KEY_A'), _control_id='right'),
            dict(validated_mapping([{'type': e.EV_REL, 'code': e.REL_WHEEL,
                                     'analog_threshold': -1}], 'KEY_B'), _control_id='wheel_down'),
            dict(validated_mapping(captured, 'KEY_C'), _control_id='forward'),
        ]
        atomic_json(self.store.root/'polychromatic-controls.json', {group.key: {'forward': captured}})
        with patch.object(assignment_store.evdev, 'InputDevice', side_effect=[secondary, pointer]), \
             patch.object(assignment_store, 'get_device_hash', side_effect=hashes.__getitem__):
            self.store.save_for_device(group, 'Work', rows)
        loaded = self.store.load(group.name, 'Work')
        self.assertEqual([r['input_combination'][0]['origin_hash'] for r in loaded],
                         [pointer_hash, pointer_hash, second_hash])
        self.assertEqual([r['_control_id'] for r in loaded], ['right', 'wheel_down', 'forward'])
        self.assertEqual(loaded[1]['input_combination'][0]['analog_threshold'], -1)
        secondary.close.assert_called_once()
        pointer.close.assert_called_once()

    def test_blackwidow_repairs_boot_key_and_routes_two_dials_separately(self):
        from evdev import ecodes as e
        from polychromatic.controller import assignment_store
        group = SimpleNamespace(name='Razer Razer BlackWidow V4 Pro',
                                paths=['boot', 'pointer', 'nkro'])
        boot = Mock(phys='usb/kbd/input0')
        boot.capabilities.return_value = {e.EV_KEY: [e.KEY_SPACE, e.KEY_F24, e.KEY_VOLUMEUP]}
        nkro = Mock(phys='usb/kbd/input1')
        nkro.capabilities.return_value = {e.EV_KEY: [e.KEY_SPACE, e.KEY_F24, e.KEY_VOLUMEUP],
                                          e.EV_REL: [e.REL_HWHEEL]}
        pointer = Mock(phys='usb/kbd/input2')
        pointer.capabilities.return_value = {e.EV_KEY: [e.KEY_VOLUMEUP], e.EV_REL: [e.REL_HWHEEL]}
        hashes = {boot: 'boot', nkro: 'nkro', pointer: 'pointer'}
        rows = [{'_control_id': str(e.KEY_SPACE),
                 'input_combination': [{'type': e.EV_KEY, 'code': e.KEY_SPACE, 'origin_hash': 'boot'}]},
                {'_control_id': str(e.KEY_F24),
                 'input_combination': [{'type': e.EV_KEY, 'code': e.KEY_F24}]},
                {'_control_id': 'command_cw',
                 'input_combination': [{'type': e.EV_REL, 'code': e.REL_HWHEEL, 'analog_threshold': 1}]},
                {'_control_id': 'volume_up',
                 'input_combination': [{'type': e.EV_KEY, 'code': e.KEY_VOLUMEUP}]}]
        with patch.object(assignment_store.evdev, 'InputDevice', side_effect=[boot, pointer, nkro]), \
             patch.object(assignment_store, 'get_device_hash', side_effect=hashes.__getitem__):
            routed = assignment_store.resolve_origins(group, rows)
        self.assertEqual([row['input_combination'][0]['origin_hash'] for row in routed],
                         ['nkro', 'nkro', 'pointer', 'pointer'])
        self.assertEqual(rows[0]['input_combination'][0]['origin_hash'], 'boot')

if __name__ == '__main__': unittest.main()

class FriendlyNameTest(unittest.TestCase):
    def test_display_names_do_not_change_event_symbols(self):
        from polychromatic.controller.assignment_store import friendly_name, event_name
        from evdev import ecodes as e
        cases = [(e.KEY_LEFTCTRL, 'Left Ctrl'), (e.KEY_KP1, 'Numpad 1'),
                 (e.BTN_SIDE, 'Mouse back / side button 1'), (e.KEY_F1, 'F1')]
        for code, label in cases:
            self.assertEqual(friendly_name(e.EV_KEY,code), label)
        self.assertEqual(event_name(e.EV_KEY,e.KEY_LEFTCTRL),'KEY_LEFTCTRL')
        self.assertEqual(friendly_name(e.EV_KEY,e.KEY_F24,device_name='BlackWidow'),'Command dial press')
        self.assertEqual(friendly_name(e.EV_KEY,e.KEY_F13,device_name='BlackWidow'),'Macro 1 (M1)')

    def test_wheel_names_preserve_direction(self):
        from polychromatic.controller.assignment_store import friendly_name
        from evdev import ecodes as e
        self.assertEqual(friendly_name(e.EV_REL,e.REL_WHEEL,1),'Scroll wheel up')
        self.assertEqual(friendly_name(e.EV_REL,e.REL_WHEEL,-1),'Scroll wheel down')
