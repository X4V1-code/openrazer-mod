# SPDX-License-Identifier: GPL-3.0-or-later
"""Named, reusable macros with a visual step editor."""
from PyQt6.QtGui import QStandardItemModel
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QListWidget,QTableWidget,QHeaderView,QComboBox,QMessageBox,QSplitter,QCompleter
from .macro_library import MacroLibrary,key_choices,recorded_steps,SHIFT_SYMBOLS
from .key_groups import populate_keys
from .assignment_store import Store,discover
from .assignments import CaptureDialog
from .tab_style import TAB_STYLESHEET

class MacrosTab(QWidget):
    library_changed = pyqtSignal()

    def __init__(self,app):
        super().__init__();self.setObjectName('MacrosTab');self.setStyleSheet(TAB_STYLESHEET);self.app=app;self.store=Store();self.library=MacroLibrary(self.store.root);self.current_id=None;self.ids=[];self.dirty=False;self.loading=False
        root=QVBoxLayout(self);root.setContentsMargins(24,20,24,20)
        heading=QLabel('Macro library');heading.setObjectName('pageTitle');root.addWidget(heading)
        split=QSplitter();split.setHandleWidth(5);sidebar=QWidget();sl=QVBoxLayout(sidebar)
        library_heading=QLabel('YOUR MACROS');library_heading.setObjectName('sectionTitle');sl.addWidget(library_heading)
        self.list=QListWidget();self.list.currentRowChanged.connect(self.select);sl.addWidget(self.list,1)
        for title,fn in [('New macro',self.new),('Delete macro',self.delete)]:b=QPushButton(title);b.clicked.connect(fn);sl.addWidget(b)
        split.addWidget(sidebar)
        edit=QWidget();el=QVBoxLayout(edit);el.addWidget(QLabel('Macro name'))
        self.name=QLineEdit();self.name.setPlaceholderText('Macro name, e.g. Copy and paste');self.name.textEdited.connect(self.changed);el.addWidget(self.name)
        self.steps=QTableWidget(0,3);self.steps.setHorizontalHeaderLabels(['Action','Key / button','Delay (ms)']);self.steps.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.steps.verticalHeader().setVisible(False);self.steps.setAlternatingRowColors(True)
        el.addWidget(self.steps,1)
        row=QHBoxLayout()
        for title,fn in [('Add key',lambda:self.add_step({'action':'tap','key':'KEY_A'})),('Add delay',lambda:self.add_step({'action':'wait','ms':100})),('Remove step',self.remove_step),('↑',lambda:self.move(-1)),('↓',lambda:self.move(1))]:b=QPushButton(title);b.clicked.connect(fn);row.addWidget(b)
        el.addLayout(row)
        row=QHBoxLayout();self.record_device=QComboBox();row.addWidget(self.record_device,1)
        self.record_button=QPushButton('Record sequence');self.record_button.clicked.connect(self.record);row.addWidget(self.record_button);el.insertLayout(2,row)
        bottom=QHBoxLayout();self.status=QLabel('Select a macro or create one.');self.status.setWordWrap(True);bottom.addWidget(self.status,1)
        save=QPushButton('Save macro');save.setObjectName('primaryAction');save.clicked.connect(self.save);bottom.addWidget(save);el.addLayout(bottom)
        split.addWidget(edit);split.setSizes([240,850]);root.addWidget(split,1)
    def changed(self,*_):
        if not self.loading:self.dirty=True;self.status.setText('Unsaved macro changes')
    def confirm_discard(self):
        return not self.dirty or QMessageBox.question(self,'Unsaved macro','Discard unsaved macro changes?',QMessageBox.StandardButton.Discard|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)==QMessageBox.StandardButton.Discard
    def set_tab(self):
        if self.app:self.app.tab_devices.set_title('Macros')
        if not self.dirty:self.refresh_list()
        old=self.record_device.currentData();self.record_device.clear();self.groups=[g for g in discover() if 'BlackWidow V4 Pro' in g.name or 'Mouse Dock Pro' in g.name or 'Basilisk V3 Pro' in g.name]
        for g in self.groups:self.record_device.addItem('BlackWidow V4 Pro' if 'BlackWidow' in g.name else 'Basilisk V3 Pro 35K',g.key)
        self.record_button.setEnabled(bool(self.groups))
        if old:self.record_device.setCurrentIndex(max(0,self.record_device.findData(old)))
    def refresh_list(self):
        data=self.library.all();self.ids=sorted(data,key=lambda i:data[i]['name'].lower());self.list.blockSignals(True);self.list.clear()
        for id in self.ids:self.list.addItem(data[id]['name'])
        if self.current_id in self.ids:self.list.setCurrentRow(self.ids.index(self.current_id))
        self.list.blockSignals(False)
    def select(self,index):
        if index<0 or index>=len(self.ids):return
        if not self.confirm_discard():
            self.list.blockSignals(True);self.list.setCurrentRow(self.ids.index(self.current_id) if self.current_id in self.ids else -1);self.list.blockSignals(False);return
        self.current_id=self.ids[index];macro=self.library.all()[self.current_id];self.loading=True;self.name.setText(macro['name']);self.load_steps(macro['steps']);self.loading=False;self.dirty=False;self.status.setText('Saved macro')
    def new(self):
        if not self.confirm_discard():return
        self.current_id=None;self.list.setCurrentRow(-1);self.name.clear();self.steps.setRowCount(0);self.dirty=False;self.name.setFocus();self.status.setText('Give your macro a name, then add steps or record.')
    def add_step(self,step):
        row=self.steps.rowCount();self.steps.insertRow(row)
        action=QComboBox()
        for label,value in [('Tap','tap'),('Press and hold','down'),('Release','up'),('Wait','wait')]:action.addItem(label,value)
        action.setCurrentIndex(action.findData(step['action']))
        key=QComboBox();key.setEditable(True);key.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if not hasattr(self, 'key_model'):
            self.key_model = QStandardItemModel(self)
            key.setModel(self.key_model)
            populate_keys(key, key_choices()+[(s,s) for s in SHIFT_SYMBOLS])
        else:
            key.setModel(self.key_model)
        key.completer().setFilterMode(Qt.MatchFlag.MatchContains);key.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive);key.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        if step.get('key'):key.setCurrentIndex(key.findData(step['key']))
        ms=QLineEdit(str(step.get('ms',100)))
        def enabled():key.setEnabled(action.currentData()!='wait');ms.setEnabled(action.currentData()=='wait')
        action.currentIndexChanged.connect(enabled);action.currentIndexChanged.connect(self.changed);key.activated.connect(self.changed);key.editTextChanged.connect(self.changed);ms.textEdited.connect(self.changed)
        self.steps.setCellWidget(row,0,action);self.steps.setCellWidget(row,1,key);self.steps.setCellWidget(row,2,ms);enabled();self.changed()
    def values(self):
        result=[]
        for row in range(self.steps.rowCount()):
            action=self.steps.cellWidget(row,0).currentData();key=self.steps.cellWidget(row,1);ms=self.steps.cellWidget(row,2)
            if action=='wait':
                delay = ms.text().strip()
                if not delay.isascii() or not delay.isdecimal() or int(delay) < 1:
                    raise ValueError(f'Enter a positive delay in milliseconds in step {row+1}.')
                result.append({'action':'wait','ms':int(delay)})
            else:
                index=key.findText(key.currentText(),Qt.MatchFlag.MatchFixedString)
                if index<0 or not key.itemData(index):raise ValueError(f'Choose a valid key in step {row+1}.')
                result.append({'action':action,'key':key.itemData(index)})
        return result
    def load_steps(self,steps):
        previous=self.loading;self.loading=True;self.steps.setRowCount(0)
        for step in steps:self.add_step(step)
        self.loading=previous
    def remove_step(self):
        row=self.steps.currentRow()
        if row>=0:self.steps.removeRow(row);self.changed()
    def move(self,direction):
        row=self.steps.currentRow();other=row+direction
        if row<0 or not 0<=other<self.steps.rowCount():return
        try:
            values=self.values();values[row],values[other]=values[other],values[row];self.load_steps(values);self.steps.selectRow(other);self.changed()
        except Exception as err:QMessageBox.warning(self,'Macros',str(err))
    def save(self):
        try:
            self.current_id = self.library.save(self.current_id, self.name.text(), self.values())
            self.dirty = False
            self.refresh_list()
            self.library_changed.emit()
            self.status.setText('Macro saved. Choose it in Assignments, then Apply.')
            return True
        except Exception as err:QMessageBox.warning(self,'Macros',str(err));return False
    def delete(self):
        if not self.current_id:return
        # Refuse deletion while referenced so existing profiles remain usable.
        import json
        for path in (self.store.root/'polychromatic'/'profile-metadata').glob('*/*.json'):
            if any(row.get('_macro_id')==self.current_id for row in json.loads(path.read_text()).values()):
                QMessageBox.warning(self,'Macro in use','Remove this macro from its device assignments before deleting it.');return
        if QMessageBox.question(self,'Delete macro','Delete this macro?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.library.delete(self.current_id);self.dirty=False;self.new();self.refresh_list()
        self.library_changed.emit()
    def record(self):
        if self.record_device.currentIndex()<0:return
        try:
            if self.steps.rowCount() and QMessageBox.question(self,'Record macro','Replace the current steps with a recording?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            group=self.groups[self.record_device.currentIndex()]
            dialog=CaptureDialog(group,True,self)
            if dialog.exec()==dialog.DialogCode.Accepted:
                self.load_steps(recorded_steps(dialog.output))
                self.changed()
            elif dialog.capture_error:
                QMessageBox.warning(self,'Recording',dialog.capture_error)
        except Exception as err:QMessageBox.warning(self,'Macros',str(err))
