#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""No hardware: nozzle preparation templates and bed-soak integration."""
import ast
import configparser
import importlib.util
import math
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest

import jinja2

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'klipper/ad5x/ad5x.cfg'
QUICK = ROOT / 'klipper/ad5x/macros/quick_actions.cfg'
START = ROOT / 'klipper/ad5x/macros/print_start.cfg'


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


package = ModuleType('nozzle_test_extras')
package.__path__ = []
sys.modules[package.__name__] = package
load_module('nozzle_test_extras.kiln_print_start',
            ROOT / 'klipper/common/extras/kiln_print_start.py')
SOAK = load_module('nozzle_test_extras.ad5x_soak',
                   ROOT / 'klipper/ad5x/extras/ad5x_soak.py')


def section(path, name):
    cfg = configparser.RawConfigParser()
    cfg.read(path, encoding='utf-8')
    return cfg['gcode_macro ' + name]


def error(message):
    raise ValueError(message)


def render(path, name, printer, params=None):
    cfg = section(path, name)
    variables = {k[len('variable_'):]: ast.literal_eval(v)
                 for k, v in cfg.items() if k.startswith('variable_')}
    env = jinja2.Environment(variable_start_string='{',
                             variable_end_string='}')
    result = env.from_string(cfg['gcode']).render(
        printer=printer, params=params or {}, action_raise_error=error,
        rawparams='', **variables)
    return [line.strip() for line in result.splitlines()
            if line.strip() and not line.lstrip().startswith('#')]


def printer_state(current=25., homed='xyz', z=220., mode='auto', channel=1):
    return {
        'toolhead': SimpleNamespace(homed_axes=homed,
                                    position=SimpleNamespace(z=z)),
        'extruder': SimpleNamespace(temperature=current, target=0.),
        'heater_bed': SimpleNamespace(temperature=25., target=0.),
        'print_stats': SimpleNamespace(state='printing'),
        'configfile': SimpleNamespace(settings={
            'extruder': {'max_temp': 350., 'min_extrude_temp': 170.},
            'heater_bed': {'max_temp': 130.},
            'ifs': {'purge_mode_variable': 'use_trash_on_print'}}),
        'save_variables': SimpleNamespace(variables={
            'kiln_z_mode': mode, 'use_trash_on_print': 2}),
        'ifs': SimpleNamespace(tool_map={'0': 1}, channel=channel,
                               loaded_source='kiln'),
        'bed_mesh': SimpleNamespace(profiles={'default': {}}),
        'ad5x_soak': SimpleNamespace(),
        'gcode_macro _PURGE_BOX_POS': SimpleNamespace(x=52.5, y=231., dy=2.),
        'gcode_macro _PREPARE_NOZZLE': SimpleNamespace(temp=170.,
                                                     standby_temp=140.),
    }


class Templates(unittest.TestCase):
    def test_cold_nozzle_softens_then_brushes_at_both_temperatures(self):
        lines = render(BASE, '_PREPARE_NOZZLE', printer_state())
        self.assertLess(lines.index('_PURGE_BOX'), lines.index('M104 S170.0'))
        self.assertLess(lines.index('M104 S170.0'), lines.index('M104 S140.0'))
        brush = [i for i, line in enumerate(lines) if line == '_NOZZLE_BRUSH']
        self.assertEqual(len(brush), 2)
        self.assertLess(lines.index('_PRINT_START_WAIT HEATER=extruder MAXIMUM=170.0'), brush[0])
        self.assertLess(brush[0], lines.index('M106 S0', brush[0]))
        self.assertLess(lines.index('M106 S0', brush[0]), brush[1])
        self.assertLess(lines.index('_PRINT_START_WAIT HEATER=extruder MAXIMUM=143.0'), brush[1])
        self.assertEqual(lines[-1], 'RESTORE_GCODE_STATE NAME=_prepare_nozzle MOVE=0')
        self.assertFalse(any(line.startswith(('M140', 'PROBE', 'G28', 'KILN_EDGE'))
                             or line.startswith('G1 E') for line in lines))

    def test_hot_nozzle_is_not_reheated(self):
        lines = render(BASE, '_PREPARE_NOZZLE', printer_state(current=220.))
        self.assertNotIn('M104 S170.0', lines)
        self.assertIn('M104 S140.0', lines)

    def test_bed_never_raised_from_homed_bottom(self):
        lines = render(BASE, '_PREPARE_NOZZLE', printer_state(z=220.))
        self.assertNotIn('G1 Z5 F600', lines)
        lines = render(BASE, '_PREPARE_NOZZLE', printer_state(z=0.2))
        self.assertLess(lines.index('G1 Z5 F600'), lines.index('_PURGE_BOX'))

    def test_invalid_temperatures_and_unhomed_are_refused(self):
        for field in ('TEMP', 'STANDBY'):
            for value in ('nan', 'inf', '-1', '0', '999', 'oops'):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    render(BASE, '_PREPARE_NOZZLE', printer_state(), {field: value})
        with self.assertRaisesRegex(ValueError, 'home the printer'):
            render(BASE, '_PREPARE_NOZZLE', printer_state(homed='xy'))

    def test_custom_standby_never_requires_cooling_below_its_target(self):
        lines = render(BASE, '_PREPARE_NOZZLE', printer_state(), {'STANDBY': '180'})
        self.assertIn('M104 S180.0', lines)
        self.assertIn('_PRINT_START_WAIT HEATER=extruder MAXIMUM=180.0', lines)

    def test_print_start_shared_preparation_and_temperatures(self):
        for mode, channel, temp in [('auto', 1, 170), ('auto', 2, 180), ('none', 1, 140)]:
            with self.subTest(mode=mode, channel=channel):
                lines = render(START, 'PRINT_START', printer_state(mode=mode, channel=channel),
                               {'BED': '60', 'EXTRUDER': '210', 'TOOL': '0'})
                prep = [line for line in lines if line.startswith('_PREPARE_NOZZLE ')]
                self.assertEqual(prep, ['_PREPARE_NOZZLE TEMP=%.1f STANDBY=140.0' % temp])
                self.assertLess(lines.index('M140 S60.0'), lines.index('G28'))
                self.assertLess(lines.index(prep[0]),
                                next(i for i, line in enumerate(lines)
                                     if line.startswith('_PRINT_START_MESH ')))
                self.assertFalse(any(line.startswith('KILN_EDGE') for line in lines))

    def test_clear_nozzle_default_and_legacy_opt_out(self):
        p = printer_state(homed='')
        p['print_stats'].state = 'standby'
        lines = render(QUICK, 'CLEAR_NOZZLE', p)
        self.assertIn('G28', lines)
        self.assertTrue(any(line.startswith('_PREPARE_NOZZLE ') for line in lines))
        old = render(QUICK, 'CLEAR_NOZZLE', p, {'HEAT': '0'})
        self.assertEqual(old.count('_NOZZLE_BRUSH'), 2)
        self.assertFalse(any(line.startswith(('_PREPARE_NOZZLE', 'M104')) for line in old))
        for params in ({'HEAT': 'oops'}, {'TEMP': 'nan'}, {'STANDBY': 'inf'}):
            with self.assertRaises(ValueError):
                render(QUICK, 'CLEAR_NOZZLE', p, params)
        for state in ('printing', 'paused'):
            p['print_stats'].state = state
            with self.assertRaisesRegex(ValueError, 'not during a print'):
                render(QUICK, 'CLEAR_NOZZLE', p)


class Gcmd:
    error = ValueError

    def __init__(self, **params):
        self.params = {'BED': 60, 'NOZZLE_SOAK': 0, 'INTERVAL': 10,
                       'WINDOW': 30, 'MAX': 30, **params}

    def get(self, name, default=None):
        return self.params.get(name, default)

    def number(self, name, default, convert, minval=None, maxval=None, above=None):
        if name not in self.params and default is None:
            return None
        value = convert(self.params.get(name, default))
        if (not math.isfinite(value) or (minval is not None and value < minval)
                or (maxval is not None and value > maxval)
                or (above is not None and value <= above)):
            raise ValueError('invalid ' + name)
        return value

    def get_float(self, name, default=None, **kwargs):
        return self.number(name, default, float, **kwargs)

    def get_int(self, name, default=None, **kwargs):
        return self.number(name, default, int, **kwargs)

    def respond_info(self, message):
        pass


class FakePrinter:
    def __init__(self):
        self.state = 'standby'
        self.objects = {}
        self.now = 0.
        self.get_reactor = lambda: self
        self.monotonic = lambda: self.now
        self.is_shutdown = lambda: False
        self.get_start_args = lambda: {}
        self.objects['print_stats'] = SimpleNamespace(
            get_status=lambda t: {'state': self.state})
        self.objects['gcode_macro _PREPARE_NOZZLE'] = object()

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def pause(self, until):
        self.now = until


class Soak(unittest.TestCase):
    def make_soak(self, temp=25.):
        soak = SOAK.BedSoak.__new__(SOAK.BedSoak)
        p = FakePrinter()
        soak.printer = soak.reactor = p
        soak.running = soak.abort = False
        soak.calibration = {'60': {'settle': 123}}
        soak.last = []
        soak.cancel_watch = SimpleNamespace(check=lambda error: None)
        state = {'bed': temp, 'target': 0, 'fan': 0, 'saved': False, 'prepare': None}
        commands = []

        def run(script):
            for line in script.splitlines():
                commands.append(line)
                if line.startswith('_PREPARE_NOZZLE') and state['prepare']:
                    state['prepare']()
                if line.startswith('M140 S'):
                    state['target'] = float(line[6:])
                    if state['target']:
                        state['bed'] = state['target']
                if line.startswith('M106 S'):
                    state['fan'] = float(line[6:])

        soak.gcode = SimpleNamespace(run_script_from_command=run, error=ValueError)
        soak._temp = lambda name: state['bed'] if name == 'heater_bed' else 140.
        soak._save = lambda: state.update(saved=True)
        soak._probe_points = lambda n: [-2.8] * n
        return soak, state, commands

    def test_preparation_precedes_bed_heating_and_measurements(self):
        soak, state, commands = self.make_soak()
        soak.cmd_BED_SOAK_CALIBRATE(Gcmd())
        prep = commands.index('_PREPARE_NOZZLE STANDBY=140.0')
        self.assertLess(commands.index('M140 S0'), prep)
        self.assertLess(commands.index('G28'), prep)
        self.assertLess(prep, commands.index('M140 S60'))
        self.assertTrue(state['saved'])
        self.assertEqual(state['target'], 0)
        self.assertEqual(state['fan'], 0)
        self.assertFalse(soak.running)
        self.assertTrue(soak.last)

    def test_clean_opt_out_never_calls_preparation(self):
        soak, state, commands = self.make_soak()
        soak.cmd_BED_SOAK_CALIBRATE(Gcmd(CLEAN=0, NOZZLE=0))
        self.assertFalse(any(line.startswith('_PREPARE_NOZZLE') for line in commands))
        self.assertTrue(state['saved'])

    def test_preflight_refusals_do_not_move_or_heat(self):
        for case in ('printing', 'paused', 'hot_bed', 'missing_helper', 'cold_nozzle'):
            with self.subTest(case=case):
                soak, state, commands = self.make_soak(45. if case == 'hot_bed' else 25.)
                if case in ('printing', 'paused'):
                    soak.printer.state = case
                if case == 'missing_helper':
                    del soak.printer.objects['gcode_macro _PREPARE_NOZZLE']
                params = {'NOZZLE': 0} if case == 'cold_nozzle' else {}
                with self.assertRaises(ValueError):
                    soak.cmd_BED_SOAK_CALIBRATE(Gcmd(**params))
                self.assertFalse(commands)
                self.assertFalse(state['saved'])

    def test_stop_during_preparation_does_not_save_or_heat_bed(self):
        soak, state, commands = self.make_soak()
        def abort():
            soak.abort = True
            state['fan'] = 255
            soak._check_cancel()
        state['prepare'] = abort
        with self.assertRaisesRegex(ValueError, 'stopped'):
            soak.cmd_BED_SOAK_CALIBRATE(Gcmd())
        self.assertNotIn('M140 S60', commands)
        self.assertEqual(commands[-4:-1], ['M140 S0', 'M104 S0', 'M106 S0'])
        self.assertFalse(state['saved'])
        self.assertFalse(soak.running)
        self.assertEqual(soak.calibration['60']['settle'], 123)

    def test_warming_during_preparation_is_rechecked(self):
        soak, state, commands = self.make_soak()
        state['prepare'] = lambda: state.update(bed=41.)
        with self.assertRaisesRegex(ValueError, 'warmed'):
            soak.cmd_BED_SOAK_CALIBRATE(Gcmd())
        self.assertNotIn('M140 S60', commands)
        self.assertFalse(state['saved'])
        self.assertEqual(state['target'], 0)

    def test_stop_during_final_probe_does_not_save(self):
        soak, state, commands = self.make_soak()
        rounds = []
        def probe(n):
            rounds.append(n)
            if len(rounds) == 4:
                soak.abort = True
            return [-2.8] * n
        soak._probe_points = probe
        with self.assertRaisesRegex(ValueError, 'stopped'):
            soak.cmd_BED_SOAK_CALIBRATE(Gcmd())
        self.assertEqual(len(rounds), 4)
        self.assertFalse(state['saved'])
        self.assertEqual(soak.calibration['60']['settle'], 123)
        self.assertEqual(state['target'], 0)
        self.assertEqual(state['fan'], 0)
        self.assertFalse(soak.running)

    def test_stop_is_checked_by_shared_heating_wait(self):
        soak, state, commands = self.make_soak()
        soak.running = soak.abort = True
        p = soak.printer
        p.config_error = ValueError
        p.objects['heaters'] = SimpleNamespace(lookup_heater=lambda name: object())
        with self.assertRaisesRegex(ValueError, 'stopped'):
            soak.cmd__PRINT_START_HEAT(Gcmd(HEATER='extruder'))


if __name__ == '__main__':
    unittest.main()
