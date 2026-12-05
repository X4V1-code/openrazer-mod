import tempfile
import unittest
from polychromatic.controller.macro_library import MacroLibrary,compile_steps,recorded_steps,output_choices
from polychromatic.controller.assignment_store import Store,validated_mapping
class MacroTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.lib=MacroLibrary(self.tmp.name)
 def test_held_keys_released_at_end(self):
  code=compile_steps([{'action':'down','key':'KEY_LEFTCTRL'},{'action':'tap','key':'KEY_C'}]);self.assertTrue(code.endswith('key_up(KEY_LEFTCTRL)'))
 def test_repeated_presses_and_long_delay(self):
  steps = [{'action':'down','key':'KEY_F'}, {'action':'wait','ms':91000}, {'action':'down','key':'KEY_F'}]
  self.assertEqual(compile_steps(steps), 'key_down(KEY_F).wait(91000).key_up(KEY_F).key_down(KEY_F).key_up(KEY_F)')
 def test_unmatched_release_rejected(self):
  with self.assertRaises(ValueError):compile_steps([{'action':'up','key':'KEY_LEFTCTRL'}])
 def test_recorded_sequence_roundtrip(self):
  code='key_down(KEY_J).\nwait(12).\nkey_up(KEY_J)';self.assertEqual(compile_steps(recorded_steps(code)),code.replace('\n',''))
 def test_library_edit_resolves_link_on_profile_save(self):
  id=self.lib.save(None,'Name',[{'action':'tap','key':'KEY_A'}]);store=Store(self.tmp.name)
  row=validated_mapping([{'type':1,'code':36}],self.lib.resolve(id));row['_macro_id']=id
  store.save('Keyboard','Default',[row]);self.lib.save(id,'Name',[{'action':'tap','key':'KEY_B'}])
  store.save('Keyboard','Default',store.load('Keyboard','Default'))
  self.assertEqual(store.load('Keyboard','Default')[0]['output_symbol'],'key(KEY_B)')
 def test_printed_output_names(self):
  choices=dict(output_choices());self.assertEqual(choices['J'],'KEY_J');self.assertEqual(choices['1 !'],'KEY_1');self.assertEqual(choices['Numpad 1'],'KEY_KP1');self.assertEqual(choices[')'],'hold_keys(KEY_LEFTSHIFT, KEY_0)')
 def test_native_preset_accepts_custom_metadata(self):
  from inputremapper.configs.preset import Preset
  id=self.lib.save(None,'Name',[{'action':'tap','key':'KEY_A'}]);s=Store(self.tmp.name)
  row=validated_mapping([{'type':1,'code':36}],self.lib.resolve(id));row.update(_macro_id=id,_control_id='36');s.save('Keyboard','Default',[row])
  p=Preset(str(s.path('Keyboard','Default')));p.load();self.assertTrue(p.is_valid());self.assertEqual(len(list(p)),1)
 def test_shifted_symbol_can_be_a_macro_step(self):
  self.assertEqual(compile_steps([{'action':'tap','key':')'}]),'modify(KEY_LEFTSHIFT,key(KEY_0))')
