import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from PyQt6.QtCore import Qt
from evdev import ecodes as e
from polychromatic.controller.assignments import AssignmentsTab,CaptureDialog
from polychromatic.controller.assignment_store import Store
from polychromatic.controller.device_canvas import keyboard_controls,mouse_controls
from polychromatic.controller.macro_library import MacroLibrary
app=QApplication.instance() or QApplication([])

class UITest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.widget=AssignmentsTab(None);self.addCleanup(self.widget.close);self.widget.error=Mock()
  self.widget.store=Store(self.tmp.name);self.widget.library=MacroLibrary(self.tmp.name)
  self.widget.groups=[SimpleNamespace(name='Razer BlackWidow V4 Pro',key='Keyboard',paths=[])]
  self.widget.device.addItem('Keyboard','Keyboard');self.widget.profile.blockSignals(True);self.widget.profile.addItem('Default');self.widget.profile.blockSignals(False)
  self.widget.canvas.set_device('keyboard')
 def select_j(self):
  self.widget.canvas.choose(next(c for c in keyboard_controls() if c.code==e.KEY_J))
 def test_diagram_click_selects_j_and_apply_saves_draft(self):
  self.widget.resize(1200,800);self.widget.pages.setCurrentIndex(1);self.widget.show();app.processEvents();self.widget.canvas.fit()
  item=self.widget.canvas.items_by_id[str(e.KEY_J)]
  pos=self.widget.canvas.mapFromScene(item.mapToScene(item.rect.center()))
  QTest.mouseClick(self.widget.canvas.viewport(),Qt.MouseButton.LeftButton,pos=pos)
  self.assertEqual(self.widget.selected_title.text(),'J')
  self.widget.key_output.setCurrentIndex(self.widget.key_output.findData('KEY_A'));self.widget.mark_editor_dirty()
  with patch.object(self.widget.store,'apply') as apply:self.widget.apply_profile();apply.assert_called_once()
  row=self.widget.store.load(self.widget.group.name,'Default')[0]
  self.assertEqual(row['output_symbol'],'KEY_A');self.assertEqual(row['_control_id'],str(e.KEY_J));self.widget.error.assert_not_called()
 def test_search_selects_the_physical_key_and_macro_outputs_are_saved_names(self):
  w = self.widget
  w.open_device('keyboard')
  for query, legend in [('g','G'), ('%', '5 %'), ('m1', 'M1')]:
   w.control_search.setText(query)
   QTest.keyClick(w.control_search, Qt.Key.Key_Return)
   self.assertEqual(w.selected_title.text(), legend)
  self.assertEqual(w.macro_choice.count(), 0)
  w.library.save(None, 'My shortcut', [{'action':'tap','key':'KEY_G'}])
  w.reload_macros()
  self.assertEqual([w.macro_choice.itemText(i) for i in range(w.macro_choice.count())], ['My shortcut'])
  self.assertEqual(w.key_output.findData('KEY_MACRO1'), -1)
  self.assertEqual(w.key_output.findText('M1'), -1)
 def test_save_and_rename_refresh_both_pickers_and_keep_assignment(self):
  from polychromatic.controller.macros_tab import MacrosTab
  w = self.widget
  w.open_device('keyboard')
  self.select_j()
  editor = MacrosTab(None)
  self.addCleanup(editor.close)
  editor.library = w.library
  editor.library_changed.connect(w.reload_macros)
  editor.name.setText('New shortcut')
  editor.add_step({'action':'tap','key':'KEY_B'})
  self.assertTrue(editor.save())
  macro_id = editor.current_id
  self.assertEqual(w.macro_choice.itemText(0), 'New shortcut')
  index = w.key_output.findText('New shortcut')
  self.assertGreaterEqual(index, 0)
  w.key_output.setCurrentIndex(index)
  w.key_output.activated.emit(index)
  editor.name.setText('Renamed shortcut')
  self.assertTrue(editor.save())
  self.assertEqual(w.macro_choice.currentText(), 'Renamed shortcut')
  self.assertEqual(w.key_output.findText('New shortcut'), -1)
  self.assertEqual(w.key_output.findData(macro_id), w.key_output.findText('Renamed shortcut'))
  self.assertTrue(w.save_assignment())
  self.assertEqual(w.rows[0]['_macro_id'], macro_id)
  self.assertEqual(w.rows[0]['output_symbol'], 'key(KEY_B)')

 def test_visible_macro_picker_assigns_a_macro_named_like_a_key(self):
  w = self.widget
  macro_id = w.library.save(None, 'G', [{'action':'tap','key':'KEY_B'}])
  w.open_device('keyboard')
  self.select_j()
  w.macro_choice.activated.emit(w.macro_choice.findData(macro_id))
  self.assertTrue(w.save_assignment())
  self.assertEqual(w.rows[0]['_macro_id'], macro_id)

 def test_unknown_mouse_button_requires_capture(self):
  self.widget.choose_control(next(c for c in mouse_controls() if c.id=='clutch'))
  self.assertIsNone(self.widget.current_inputs);self.assertFalse(self.widget.save_assignment())
 def test_invalid_advanced_draft_does_not_start_service(self):
  self.select_j();self.widget.action.setCurrentIndex(4);self.widget.output.setPlainText('no_such_macro()')
  with patch.object(self.widget.store,'apply') as apply:self.widget.apply_profile();apply.assert_not_called()
  self.widget.error.assert_called_once()
 def test_macro_can_be_assigned_and_retains_link(self):
  id=self.widget.library.save(None,'Test macro',[{'action':'tap','key':'KEY_B'}]);self.widget.reload_macros();self.select_j();self.widget.action.setCurrentIndex(2)
  self.assertTrue(self.widget.save_assignment())
  self.assertEqual(self.widget.store.load(self.widget.group.name,'Default')[0]['_macro_id'],id)
 def test_stop_scoped_to_selected_device(self):
  with patch.object(self.widget.store,'stop') as stop:self.widget.stop_profile();stop.assert_called_once_with(self.widget.group)
 def test_macro_records_f12_and_long_pauses_until_stop_button(self):
  from evdev import InputEvent
  device = Mock()
  device.read.side_effect = [
   [InputEvent(1, 0, e.EV_KEY, e.KEY_F12, 1)],
   [InputEvent(92, 0, e.EV_KEY, e.KEY_F12, 0)],
   [InputEvent(93, 0, e.EV_KEY, e.KEY_F, 1)],
  ]
  group = SimpleNamespace(paths=['fake'], names=['fake'], key='fake')
  with patch('polychromatic.controller.assignments.discover',return_value=[]), \
       patch('polychromatic.controller.assignments.evdev.InputDevice',return_value=device), \
       patch('polychromatic.controller.assignments.get_device_hash',return_value='fake'):
   dialog = CaptureDialog(group, True, self.widget)
  dialog.start_time = 0
  dialog.poll()
  dialog.poll()
  self.assertTrue(dialog.timer.isActive())
  dialog.stop_button.click()
  self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)
  self.assertEqual(dialog.output.split('.\n'), ['key_down(KEY_F12)', 'wait(91000)', 'key_up(KEY_F12)',
                                               'wait(1000)', 'key_down(KEY_F)', 'key_up(KEY_F)'])
  device.close.assert_called_once()
 def test_capture_closes_devices_on_cancel(self):
  device=Mock()
  with patch('polychromatic.controller.assignments.evdev.InputDevice',return_value=device),patch('polychromatic.controller.assignments.get_device_hash',return_value='hash'):
   dialog=CaptureDialog(SimpleNamespace(paths=['fake']),False,self.widget);dialog.reject();device.close.assert_called_once();self.assertFalse(dialog.timer.isActive())
 def test_other_peripheral_learns_both_directions_and_reopens_macro(self):
  from PyQt6.QtWidgets import QDialog
  w = self.widget
  group = SimpleNamespace(name='USB dial', key='dial', paths=['fake'])
  with patch('polychromatic.controller.assignments.discover', return_value=[group]):
   w.refresh_devices()
  w.open_other.click()
  self.assertEqual(w.group, group)
  self.assertFalse(w.learn_button.isHidden())
  self.assertTrue(w.canvas.isHidden())
  dialog = Mock()
  dialog.exec.return_value = QDialog.DialogCode.Accepted
  with patch.object(w.store, 'state', return_value='STOPPED'), \
       patch('polychromatic.controller.assignments.CaptureDialog', return_value=dialog), \
       patch('polychromatic.controller.assignments.QInputDialog.getText',
             side_effect=[('Left', True), ('Right', True), ('Right', True)]):
   for direction in [-1, 1, 1]:
    dialog.inputs = [dict(type=e.EV_REL, code=e.REL_WHEEL, analog_threshold=direction, origin_hash='dial-interface')]
    w.learn_button.click()
  w.error.assert_not_called()
  self.assertEqual(w.learned.count(), 2)
  self.assertEqual(w.selected_title.text(), 'Right')
  macro = w.library.save(None, 'My action', [dict(action='tap', key='KEY_G')])
  w.reload_macros()
  w.macro_choice.activated.emit(w.macro_choice.findData(macro))
  group.paths = []
  self.assertTrue(w.save_assignment())
  w.go_back()
  w.open_other.click()
  w.learned.itemClicked.emit(w.learned.item(0))
  self.assertEqual(w.current_inputs[0]['analog_threshold'], -1)
  w.learned.itemClicked.emit(w.learned.item(1))
  self.assertEqual(w.current_inputs[0]['analog_threshold'], 1)
  self.assertEqual(w.current_inputs[0]['origin_hash'], 'dial-interface')
  self.assertEqual(w.macro_choice.currentData(), macro)
  w.error.assert_not_called()

 def test_only_keyboard_and_mouse_are_offered(self):
  with patch('polychromatic.controller.assignments.discover',return_value=[self.widget.groups[0],SimpleNamespace(name='Razer Mouse Dock Pro',key='Dock'),SimpleNamespace(name='Razer Strider Chroma',key='Mat')]):self.widget.refresh_devices()
  self.assertEqual(len(self.widget.groups),2)
 def test_numpad_label_is_distinct_and_all_keys_have_unique_ids(self):
  keys=keyboard_controls();self.assertEqual(len(keys),len({c.id for c in keys}))
  self.assertEqual(next(c for c in keys if c.code==e.KEY_KP1).name,'Numpad 1')
  self.assertEqual(next(c for c in keys if c.code==e.KEY_1).name,'1 !')

 def test_all_118_physical_controls_and_both_dial_directions(self):
  keys=keyboard_controls()
  self.assertEqual({c.physical_id for c in keys},set(range(1,119)))
  self.assertEqual(len(keys),121)
  for id,direction in [('command_cw',1),('command_ccw',-1)]:
   c=next(c for c in keys if c.id==id)
   self.widget.choose_control(c)
   self.assertEqual(self.widget.current_inputs,[{'type':e.EV_REL,'code':e.REL_HWHEEL,'analog_threshold':direction}])

 def test_volume_roller_targets_are_split_in_the_top_right_dial(self):
  controls={c.id:c for c in keyboard_controls()}
  up,down=controls['volume_up'],controls['volume_down']
  self.assertTrue(up.overlay and down.overlay)
  self.assertEqual(up.rect[0],down.rect[0])
  self.assertEqual(up.rect[2],down.rect[2])
  self.assertEqual(up.rect[1]+up.rect[3],down.rect[1])
  self.assertGreaterEqual(up.rect[0],1000)
  numpad_top=min(c.rect[1] for c in controls.values() if c.name.lower().startswith('numpad'))
  self.assertLess(down.rect[1]+down.rect[3],numpad_top)

 def test_ordinary_key_is_assignable_without_capture(self):
  self.select_j()
  self.assertEqual(self.widget.current_inputs,[{'type':e.EV_KEY,'code':e.KEY_J}])
  self.assertFalse(self.widget.selected_hint.isVisible())

 def test_typed_output_applies_without_committing_combo_entry(self):
  self.select_j()
  editor = self.widget.key_output.lineEdit()
  editor.selectAll()
  QTest.keyClicks(editor, 'B')
  self.assertTrue(self.widget.editor_dirty)
  with patch.object(self.widget.store,'apply') as apply:
   self.widget.apply_profile()
  apply.assert_called_once_with(self.widget.group,'Default')
  self.assertEqual(self.widget.rows[0]['output_symbol'],'KEY_B')

 def test_primary_assignment_button_activates_saved_output(self):
  self.select_j()
  self.widget.key_output.setCurrentIndex(self.widget.key_output.findData('KEY_B'))
  with patch.object(self.widget.store, 'apply') as apply:
   self.widget.apply_assignment_button.click()
  apply.assert_called_once_with(self.widget.group, 'Default')
  self.assertEqual(self.widget.store.load(self.widget.group.name,'Default')[0]['output_symbol'],'KEY_B')
 def test_identified_keyboard_input_is_reused_for_other_keys(self):
  Store(self.tmp.name).root.mkdir(parents=True,exist_ok=True)
  from polychromatic.controller.assignment_store import atomic_json
  atomic_json(self.widget.calibration_path(),{'Keyboard':{'_keyboard_origin_hash':'input-one'}})
  key_k=next(c for c in keyboard_controls() if c.code==e.KEY_K)
  self.widget.choose_control(key_k)
  self.assertEqual(self.widget.current_inputs,[{'type':e.EV_KEY,'code':e.KEY_K,'origin_hash':'input-one'}])

 def test_identifying_a_keyboard_key_saves_shared_input_origin(self):
  from PyQt6.QtWidgets import QDialog
  key_j=next(c for c in keyboard_controls() if c.code==e.KEY_J)
  self.widget.current_control=key_j
  dialog=Mock()
  dialog.exec.return_value=QDialog.DialogCode.Accepted
  dialog.inputs=[{'type':e.EV_KEY,'code':e.KEY_J,'origin_hash':'input-one'}]
  with patch('polychromatic.controller.assignments.CaptureDialog',return_value=dialog), \
       patch.object(self.widget.store,'state',return_value='STOPPED'):
   self.widget.capture_input()
  self.assertEqual(self.widget.calibration()['Keyboard']['_keyboard_origin_hash'],'input-one')

class MacroUITest(unittest.TestCase):
 def test_visual_step_editor_saves_and_reloads_named_macro(self):
  from polychromatic.controller.macros_tab import MacrosTab
  with tempfile.TemporaryDirectory() as tmp:
   widget=MacrosTab(None);widget.store=Store(tmp);widget.library=MacroLibrary(tmp)
   widget.name.setText('J then numpad 1');widget.add_step({'action':'tap','key':'KEY_J'});widget.add_step({'action':'wait','ms':80});widget.add_step({'action':'tap','key':'KEY_KP1'})
   self.assertTrue(widget.save());id=widget.current_id
   widget.new();widget.select(widget.ids.index(id))
   self.assertEqual(widget.name.text(),'J then numpad 1');self.assertEqual(widget.values()[2]['key'],'KEY_KP1');widget.dirty=False;widget.close()
