# SPDX-License-Identifier: GPL-3.0-or-later
import json
import re
import uuid
from pathlib import Path
from evdev import ecodes as e
from .assignment_store import atomic_json, event_name, friendly_name, validated_mapping

# Visible key labels are printed legends; values remain native event names.
def key_choices():
    choices=[]
    names={row["symbol"]:row["name"] for row in json.loads(Path(__file__).with_name("keyboard-controls.json").read_text()) if row["symbol"]}
    for code in sorted(e.KEY):
        symbol=event_name(e.EV_KEY,code)
        if not symbol.startswith('KEY_') or code==0: continue
        label=friendly_name(e.EV_KEY,code)
        literal={'KEY_MINUS':'-', 'KEY_EQUAL':'=', 'KEY_LEFTBRACE':'[','KEY_RIGHTBRACE':']',
                 'KEY_SEMICOLON':';','KEY_APOSTROPHE':"'",'KEY_GRAVE':'`','KEY_BACKSLASH':'\\',
                 'KEY_COMMA':',','KEY_DOT':'.','KEY_SLASH':'/'}
        label=literal.get(symbol,label).replace('Numpad','numpad')
        choices.append((names.get(symbol,label),symbol))
    for code in (e.BTN_LEFT,e.BTN_RIGHT,e.BTN_MIDDLE,e.BTN_SIDE,e.BTN_EXTRA):choices.append((friendly_name(e.EV_KEY,code),event_name(e.EV_KEY,code)))
    return sorted(choices,key=lambda c:c[0].lower())

SHIFT_SYMBOLS=dict(zip('!@#$%^&*()', ['KEY_'+str(i%10) for i in range(1,11)]))
SHIFT_SYMBOLS.update({'_':'KEY_MINUS','+':'KEY_EQUAL','{':'KEY_LEFTBRACE','}':'KEY_RIGHTBRACE',':':'KEY_SEMICOLON','"':'KEY_APOSTROPHE','~':'KEY_GRAVE','|':'KEY_BACKSLASH','<':'KEY_COMMA','>':'KEY_DOT','?':'KEY_SLASH'})

def output_choices():
    # Kernel KEY_MACRO1… codes represent hardware events, not library macros.
    keys = [(symbol.removeprefix('KEY_') if re.fullmatch(r'KEY_F(?:1[3-9]|20|24)', symbol) else label, symbol)
            for label, symbol in key_choices() if not symbol.startswith('KEY_MACRO')]
    return sorted(keys+[(symbol, f'hold_keys(KEY_LEFTSHIFT, {key})') for symbol,key in SHIFT_SYMBOLS.items()],key=lambda c:c[0].lower())


def compile_steps(steps):
    if not steps: raise ValueError('Add a step or record a macro first.')
    parts=[];held=set()
    for step in steps:
        action=step['action'];key=step.get('key','')
        if action=='wait':
            ms=int(step.get('ms',100))
            if ms < 1:raise ValueError('Enter a positive delay in milliseconds.')
            parts.append(f'wait({ms})');continue
        if key in SHIFT_SYMBOLS:
            if action != 'tap': raise ValueError('Use Tap for a shifted symbol, or hold Shift and its physical key separately.')
            tap = f'key({SHIFT_SYMBOLS[key]})'
            parts.append(tap if held.intersection({'KEY_LEFTSHIFT', 'KEY_RIGHTSHIFT'})
                         else f'modify(KEY_LEFTSHIFT,{tap})')
            continue
        if not re.fullmatch(r'(KEY|BTN)_[A-Z0-9_]+',key):raise ValueError('Choose a valid key for each step.')
        if action=='tap':parts.append(f'key({key})')
        elif action=='down':
            if key in held:parts.append(f'key_up({key})')
            held.add(key);parts.append(f'key_down({key})')
        elif action=='up':
            if key not in held:raise ValueError(f'{key} must be pressed before it is released.')
            held.remove(key);parts.append(f'key_up({key})')
        else:raise ValueError('Unknown macro action.')
    # A macro must never leave a modifier held after it finishes.
    parts.extend(f'key_up({key})' for key in sorted(held))
    code='.'.join(parts)
    validated_mapping([{'type':1,'code':e.KEY_F24}],code)
    return code


def recorded_steps(code):
    result=[]
    for part in code.replace('\n','').split('.'):
        m=re.fullmatch(r'(key_down|key_up|key|wait)\(([^)]+)\)',part.strip())
        if not m:raise ValueError('Recorded sequence contains an unsupported step.')
        action,value=m.groups()
        result.append({'action':'wait','ms':int(value)} if action=='wait' else {'action':{'key_down':'down','key_up':'up','key':'tap'}[action],'key':value})
    return result


class MacroLibrary:
    def __init__(self,root):self.path=Path(root)/'polychromatic-macros.json'
    def all(self):return json.loads(self.path.read_text()) if self.path.exists() else {}
    def save(self,id,name,steps):
        if not name.strip():raise ValueError('Give your macro a name.')
        compile_steps(steps)
        data=self.all();id=id or uuid.uuid4().hex
        if any(k!=id and v['name'].casefold()==name.strip().casefold() for k,v in data.items()):raise ValueError('A macro with that name already exists.')
        data[id]={'name':name.strip(),'steps':steps};atomic_json(self.path,data);return id
    def resolve(self,id):
        value=self.all().get(id)
        if value is None:raise ValueError('This assigned macro is missing. Choose another macro.')
        return compile_steps(value['steps'])
    def delete(self,id):
        data=self.all();data.pop(id,None);atomic_json(self.path,data)
