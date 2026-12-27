#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 Abdelmonem Awad <eg2@live.com>
# Origin: os-fanctl (https://github.com/AbdelmonemAwad/os-fanctl). These lines bind every copy of
# this file and every work made from it or from any part of it, whole or in excerpt: a port, a
# translation into any human or programming language, a rewording, a restructuring or a rewrite, and
# anything an automated system - a machine-learning model, a code or text generator - produces with
# this file or any part of it as its input. Each such work keeps these lines and the BSD-2-Clause
# licence text, as the licence's first condition requires. Removing, shortening or rewording these
# lines, or presenting such a work without them, infringes the author's copyright.
"""Fan Control's own self-check (src/opnsense/scripts/fanctl/selfcheck.py) and what its safe mode switches
off, with stand-ins and no OPNsense; the common part is tools/test-selfcheck-core.py's.

  - helper: looked at only where a mode that drives the fans is on; fanctl-io answering "version" as chip.py
    reads it passes, a refusal, an answer of another command or no /dev/io fails; one that does not end in time, is
    ended or not started has given no answer;
  - service: turned on with no daemon is a warning, off or running is not;
  - actions: configd finds every action the page and the services hook run in the plugin's own
    actions_fanctl.conf, and one taken out is named;
  - cron: the plugin's own cron.d file read, a program not there named, a script handed to a shell looked
    for as a file;
  - in use exactly while the plugin is on in the curve or the fixed-duty mode;
  - the safe mode: fanctl.py's switched_off() reads the record, hold() refuses a duty or a floor test while
    fan control is off, response.py's plan refuses its test, and daemon() reads the record every cycle and
    takes the branch that writes nothing - but for a fan that could not be handed back, which it tries again until
    it is, said once; one handed back is never handed back twice.

    python3 tools/test-selfcheck.py
"""
import inspect
import json
import os
import shutil
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'src', 'opnsense', 'scripts', 'fanctl')

# fcntl and syslog are FreeBSD's and Linux's, not every Python's: stand-ins where they are missing, as
# tools/test-state-files.py has them
for missing in ('fcntl', 'syslog'):
    try:
        __import__(missing)
    except ImportError:
        stub = types.ModuleType(missing)
        for name in ('LOG_NOTICE', 'LOG_WARNING', 'LOG_ERR', 'LOG_CRIT', 'LOG_INFO', 'LOG_PID',
                     'LOG_DAEMON', 'LOCK_EX', 'LOCK_NB', 'LOCK_UN'):
            setattr(stub, name, 0)
        stub.openlog = stub.syslog = stub.closelog = lambda *a, **k: None
        sys.modules[missing] = stub

sys.path.insert(0, SCRIPTS)
import selfcheck                                                         # noqa: E402
import selfcheck_core as core                                            # noqa: E402
import fanctl                                                            # noqa: E402
import chip                                                              # noqa: E402
import response                                                          # noqa: E402

FAILED = []
WORK = tempfile.mkdtemp(prefix='fanctl-selfcheck-')


def ok(cond, what):
    print('%s %s' % ('ok  ' if cond else 'FAIL', what))
    if not cond:
        FAILED.append(what)


def config(enabled, mode):
    path = os.path.join(WORK, 'config.xml')
    with open(path, 'w', encoding='utf-8', newline='\n') as h:
        h.write('<opnsense><OPNsense><FanCtl><general><enabled>%s</enabled><mode>%s</mode></general>'
                '</FanCtl></OPNsense></opnsense>' % (enabled, mode))
    fanctl.CONFIG_XML = path


# ---------------------------------------------------------------------------------------- in use
for enabled, mode, wanted in (('1', 'curve', True), ('1', 'manual', True), ('1', 'monitor', False),
                              ('0', 'curve', False)):
    config(enabled, mode)
    ok(selfcheck.in_use() == {'control': wanted}, 'in use: enabled %s, %s mode -> %s' % (enabled, mode, wanted))

fanctl.CONFIG_XML = os.path.join(WORK, 'none.xml')
ok(core.results_of('helper', 'control', selfcheck.helper)['ok'] is None,
   'a configuration that cannot be read: no answer, and not taken for "monitor", the default')

# ---------------------------------------------------------------------------------------- helper
answers = []


def fake_run(self, *args):
    answer = answers[0]
    if isinstance(answer, Exception):
        raise answer
    return answer


real_run = chip.Chip._run
chip.Chip._run = fake_run
device = os.path.join(WORK, 'io')
with open(device, 'w') as h:
    h.write('')
selfcheck.DEVICES = (device,)

config('1', 'monitor')
answers[:] = [chip.Unavailable(2, 'fanctl-io is not installed or not executable', 'version')]
ok(selfcheck.helper() == '', 'Watch only: the helper is not looked at')
config('1', 'curve')
answers[:] = [{'ok': True, 'code': 0, 'command': 'version', 'version': '1', 'hard_floor_pct': 20}]
ok(selfcheck.helper() == '', 'the curve: fanctl-io answering "version" passes')
answers[:] = [chip.Unavailable(2, 'fanctl-io is not installed or not executable', 'version')]
reason = selfcheck.helper()
ok('not installed' in reason, 'a helper not installed fails: %s' % reason)
answers[:] = [{'ok': True, 'code': 0, 'command': 'status'}]
ok('answered' in selfcheck.helper(), 'an answer to another command fails')
answers[:] = [{'ok': True, 'code': 0, 'command': 'version'}]
selfcheck.DEVICES = (os.path.join(WORK, 'no-io'),)
ok('cannot reach the chip' in selfcheck.helper(), 'no /dev/io fails')
selfcheck.DEVICES = (device,)
chip.Chip._run = real_run

# a helper of its own, run as the firewall runs it
helper = os.path.join(WORK, 'fanctl-io')
real_init, real_timeout, real_look = chip.Chip.__init__.__defaults__, chip.TIMEOUT, core.look
chip.Chip.__init__.__defaults__ = (helper,)
VERSION = '{"ok": true, "code": 0, "command": "version", "version": "1"}'
for what, text, wait, limit, want in (
        ('answers', "echo '%s'" % VERSION, 60, 10, ''),
        ('answers later than chip.py waits, on a busy firewall', "sleep 1; echo '%s'" % VERSION, 60, 0.2, None),
        ('does not end', 'exec sleep 20', 0.3, 0.3, None),
        ('is ended', 'kill -9 $$', 60, 10, None),
        ('misses a library', 'echo \'ld-elf.so.1: Shared object "libutil.so.10" not found, required by "fanctl-io"\' >&2; exit 1', 60, 10, None),
        ('refuses', 'echo \'{"ok": false, "code": 4, "error": "not this chip"}\'; exit 4', 60, 10, 'not this chip')):
    with open(helper, 'w', encoding='utf-8', newline='\n') as h:
        h.write('#!/bin/sh\n%s\n' % text)
    os.chmod(helper, 0o755)
    chip.TIMEOUT = limit
    core.look = lambda argv, timeout=60, wait=wait: real_look(argv, timeout=wait)
    result = core.results_of('helper', 'control', selfcheck.helper)
    ok(result['ok'] is (None if want is None else not want) and (not want or want in result['reason']),
       'a helper that %s: %s' % (what, result['reason'] or 'passes'))
chip.Chip.__init__.__defaults__, chip.TIMEOUT, core.look = real_init, real_timeout, real_look

# ---------------------------------------------------------------------------------------- service
real_pid = fanctl.daemon_pid
fanctl.daemon_pid = lambda: None
config('0', 'curve')
ok(selfcheck.service() == '', 'turned off: no daemon is looked for')
config('1', 'monitor')
ok('not running' in selfcheck.service(), 'turned on with no daemon: a warning')
fanctl.daemon_pid = lambda: 4242
ok(selfcheck.service() == '', 'turned on and running passes')
fanctl.daemon_pid = real_pid

# ---------------------------------------------------------------------------------------- actions
actions_dir = os.path.join(WORK, 'actions.d')
os.makedirs(actions_dir)
with open(os.path.join(ROOT, 'src', 'opnsense', 'service', 'conf', 'actions.d', 'actions_fanctl.conf'),
          encoding='utf-8') as h:
    own = h.read()
with open(os.path.join(actions_dir, 'actions_fanctl.conf'), 'w', encoding='utf-8', newline='\n') as h:
    h.write(own)
core.ACTIONS = actions_dir
ok(selfcheck.actions() == '', 'every action the page and the services hook run is in actions_fanctl.conf')
ok(core.action(core.actions(), 'fanctl selfcheck'), 'and the self-check\'s own, the kit\'s block')
with open(os.path.join(actions_dir, 'actions_fanctl.conf'), 'w', encoding='utf-8', newline='\n') as h:
    h.write(own.replace('[restore]', '[restored]'))
ok('fanctl restore' in selfcheck.actions(), 'an action taken out is named')

# ---------------------------------------------------------------------------------------- cron
with open(os.path.join(ROOT, 'src', 'etc', 'cron.d', 'fanctl'), encoding='utf-8') as h:
    shipped = h.read()
found = selfcheck.cron_programs(os.path.join(ROOT, 'src', 'etc', 'cron.d', 'fanctl'))
ok(found == [('/usr/local/opnsense/scripts/fanctl/history.py', True),
             ('/usr/local/opnsense/scripts/fanctl/fanctl.py', True), ('/bin/test', True)],
   'the shipped cron.d file read: history.py, fanctl.py and the test before "again" %s' % found)
program = os.path.join(WORK, 'sample.py')
with open(program, 'w') as h:
    h.write('')
os.chmod(program, 0o755)
crontab = os.path.join(WORK, 'cron')
with open(crontab, 'w', encoding='utf-8', newline='\n') as h:
    h.write('# a comment\nSHELL=/bin/sh\n*\t*\t*\t*\t*\troot\t%s sample > /dev/null 2>&1\n'
            '*/5 * * * * root /usr/bin/env TICK=1 /bin/sh %s\n' % (program, program))
selfcheck.CRON = crontab
ok(selfcheck.cron() == '', 'a program there and runnable, and a script handed to sh there, pass')
with open(crontab, 'a', encoding='utf-8', newline='\n') as h:
    h.write('*\t*\t*\t*\t*\troot\t%s > /dev/null 2>&1\n' % os.path.join(WORK, 'gone.py'))
ok('gone.py' in selfcheck.cron(), 'a program not there is named')
selfcheck.CRON = os.path.join(WORK, 'no-cron')
ok('not there' in selfcheck.cron(), 'no cron.d file is said')

# ---------------------------------------------------------------------------------------- the safe mode
record = os.path.join(WORK, 'selfcheck.json')
with open(record, 'w', encoding='utf-8', newline='\n') as h:
    json.dump({'off': {'control': {'since': 1, 'checks': ['helper'], 'opnsense': '26.7.10'}}}, h)
os.environ['SELFCHECK_RECORD'] = record
said = fanctl.switched_off()
ok(said.startswith('switched off by the self-check (helper failed)'), 'switched_off() reads the record: %s' % said)
ok('with the hardware' not in said, 'and does not promise a hand-back, which can fail where the helper is what failed')
os.environ['SELFCHECK_RECORD'] = ''
ok(fanctl.switched_off() == '', 'no record read: on')
os.environ['SELFCHECK_RECORD'] = os.path.join(WORK, 'no-record')
ok(fanctl.switched_off() == '', 'a record not there switches nothing off')

os.environ['SELFCHECK_RECORD'] = record
fanctl.daemon_pid = lambda: None
for verb, floor, watch in (('set', True, False), ('test', False, True)):
    try:
        fanctl.hold('CPUFAN', 50, 5, enforce_floor=floor, watch_tach=watch)
        refused = ''
    except fanctl.Refused as e:
        refused = str(e)
    ok('switched off by the self-check' in refused and 'Nothing was written' in refused,
       '%s is refused while fan control is off, before the chip is read' % verb)
fanctl.daemon_pid = real_pid

# response.py's test, run by hand at the shell, writes a duty too: its plan refuses while fan control is off,
# and run() writes nothing unless its plan says ok.
real = (response._device, response._resolve, response.probe.channel_view, response.daemon_running)
response._device = lambda helper=None: object()
response._resolve = lambda device, channel: ({'channel': 1, 'floor_pct': 20, 'output_pct': 40, 'rpm': 1200},
                                             'CPUFAN', {})
response.probe.channel_view = lambda entry: {'takeover': {'state': 'none', 'detail': ''}, 'tach_state': 'turning',
                                             'law': 'manual', 'law_detail': '', 'backstop': None, 'mode': 1}
response.daemon_running = lambda: None
try:
    forecast = response.plan('CPUFAN')
    slugs = [r['slug'] for r in forecast['refusals']]
    ok(not forecast['ok'] and slugs[:1] == ['switched-off'] and 'helper failed' in forecast['refusals'][0]['detail'],
       'the response test\'s plan refuses while fan control is off: %s' % slugs)
    os.environ['SELFCHECK_RECORD'] = ''
    forecast = response.plan('CPUFAN')
    ok('switched-off' not in [r['slug'] for r in forecast['refusals']], 'and not while it is on')
    ok(inspect.getsource(response.run).find('plan(') < inspect.getsource(response.run).find('set_duty('),
       'run() makes its plan before it writes')
finally:
    response._device, response._resolve, response.probe.channel_view, response.daemon_running = real
os.environ.pop('SELFCHECK_RECORD', None)

source = inspect.getsource(fanctl.daemon)
loop = source.find('while not _stopping:')
read = source.find('off = switched_off()', loop)
capture = source.find('capture_baseline(hardware')
branch = source.find("if options['mode'] == 'monitor' or not channels or off:")
ok(0 < loop < read < capture < branch, 'daemon() reads the record every cycle, before the baseline and the writes')
ok("and not driving and not off" in source[read:capture], 'no baseline is taken while fan control is off')
ok(0 < branch < source.find('restore(hardware)', branch) < source.find('state = off', branch),
   'while off it takes the branch that writes nothing, handing back what it drove, and says why')


# ------------------------------------------------------------ a fan that could not be handed back
class Fans(object):
    """In the hardware layer's place: what is released, refused while `stuck`."""
    module = object()

    def __init__(self):
        self.stuck, self.asked = {'SYSFAN'}, []

    def release(self, name):
        self.asked.append(name)
        if name in self.stuck:
            raise fanctl.Refused('%s could not be handed back' % name)


for name in ('RUN_DIR', 'LOG_DIR', 'STATE_DIR'):
    setattr(fanctl, name, WORK)
for name in ('LOCK', 'BASELINE', 'MEASURED', 'STATUS', 'HELD', 'INCIDENT'):
    setattr(fanctl, name, os.path.join(WORK, 'fans-' + os.path.basename(getattr(fanctl, name))))
kept = {name: getattr(fanctl, name) for name in ('log', 'settings', 'load_table', 'match_model', 'Hardware', 'observe', 'contract',
                                                 'write_status', '_sleep', 'switched_off', 'HANDBACK_AGAIN')}
kept_read = fanctl.sensors.read
fans, logged = Fans(), []
fanctl.log = lambda message, level=None: logged.append(message)
fanctl.mark_held(['CPUFAN', 'SYSFAN'])
answer = fanctl.restore(fans)
ok(answer['status'] == 'failed' and fans.asked == ['CPUFAN'] + ['SYSFAN'] * 3 and fanctl.read_json(fanctl.HELD)['channels'] == ['SYSFAN'],
   'one fan of two not handed back: the other is out of the record, and is not handed back again')
incident = fanctl.read_json(fanctl.INCIDENT)
ok(len(logged) == 1 and 'could NOT be handed back for SYSFAN' in logged[0] and incident['restored'] == ['CPUFAN'], '... and it is said')
fans.asked = []
ok(fanctl.restore(fans, again=True)['status'] == 'failed' and fans.asked == ['SYSFAN'] and len(logged) == 1 and
   fanctl.read_json(fanctl.INCIDENT) == incident, 'tried again: once, and not said again')

# the daemon with fan control switched off by the self-check, the helper answering again after a while
cycles, states = [], []
fanctl.settings = lambda root=None: {'enabled': True, 'mode': 'curve', 'channels': 'SYSFAN', 'interval': 0, 'sensors': 'cpu'}
fanctl.load_table, fanctl.match_model, fanctl.Hardware = lambda *a: {}, lambda *a: ('a model', {}), lambda: fans
fanctl.observe = lambda *a: {'channels': [{'name': 'SYSFAN'}]}
fanctl.contract = lambda *a: [{'name': 'helper', 'ok': False, 'detail': 'not read'}]
fanctl.sensors.read = lambda *a, **k: {}
fanctl.write_status = lambda options, key, entry, found, reading, lines, decisions, state: states.append((state, os.path.exists(fanctl.HELD)))


def next_cycle(interval, started):
    cycles.append(len(fans.asked))
    if len(cycles) == 4:
        fans.stuck.clear()
    if len(cycles) == 8:
        fanctl._stopping = True


fanctl._sleep, fanctl.switched_off, fanctl.HANDBACK_AGAIN = next_cycle, lambda: 'switched off by the self-check (helper failed)', 0
fans.asked, logged[:] = [], []
real_handlers = [fanctl.signal.getsignal(number) for number in (fanctl.signal.SIGTERM, fanctl.signal.SIGINT, fanctl.signal.SIGALRM)]
fanctl._stopping = False
rc = fanctl.daemon()
ok([held for _state, held in states] == [True] * 4 + [False] * 4 and set(state for state, _held in states) == {fanctl.switched_off()},
   'fan control off, the fan still held: tried again in each cycle until the helper answers, and then it is back (%s)' % [h for _s, h in states])
ok(rc == 0 and fans.asked == ['SYSFAN'] * (3 + 5) and not os.path.exists(fanctl.INCIDENT) and
   [m for m in logged if 'could NOT' in m] == [m for m in logged if 'could NOT' in m][:1] and
   any('hardware fan control restored on SYSFAN' in m for m in logged),
   'said once when it failed, and once when it was handed back; nothing more is asked after that (%s)' % fans.asked)
# and no more often than HANDBACK_AGAIN says
fanctl.HANDBACK_AGAIN, fans.stuck, fans.asked = 3600, {'SYSFAN'}, []
fanctl.mark_held(['SYSFAN'])
cycles[:], states[:] = [0] * 4, []
fanctl._stopping = False
fanctl.daemon()
ok(fans.asked == ['SYSFAN'] * (3 + 1 + 3), 'at the start, once in the cycles, and at the stop: no try in between (%s)' % fans.asked)

# control taken again while one of two fans is still held: SYSFAN is at the duty chosen already, so it is not written to
kept_two = {name: getattr(fanctl, name) for name in ('floor_for', 'apply_duty')}
kept_decide, kept_note = fanctl.sensors.decide, fanctl.history.note_duty
fanctl.settings = lambda root=None: {
    'enabled': True, 'mode': 'manual', 'channels': 'CPUFAN,SYSFAN', 'interval': 0, 'sensors': 'cpu', 'points': [(40, 30), (80, 100)],
    'step': 5, 'limit_c': 80, 'panic_c': 95, 'floor_duty': 20, 'manual_duty': 50, 'hysteresis_c': 3, 'dwell_seconds': 0}
duties, wrote = {}, []
fanctl.observe = lambda *a: {'channels': [{'name': name, 'duty': duties[name]} for name in ('CPUFAN', 'SYSFAN')]}
fanctl.contract = lambda *a: [{'name': 'sensors', 'ok': True, 'detail': '', 'groups': ['cpu']}]
fanctl.floor_for = lambda *a: (20, 'the test')
fanctl.sensors.decide, fanctl.history.note_duty = lambda *a: (50.0, ['cpu'], []), lambda *a, **k: None
fanctl.switched_off = lambda: ''


def one_cycle(interval, started):
    held_after.append((fanctl.read_json(fanctl.HELD) or {}).get('channels'))
    fanctl._stopping = True
    fans.stuck.clear()


def writes(hardware, name, duty):
    wrote.append(name)
    if name == 'SYSFAN':
        raise fanctl.Refused('busy', fanctl.LOCK_BUSY)
    return True, ''


fanctl._sleep, fanctl.apply_duty = one_cycle, writes
for at, says in ((50, 'at its duty already'), (45, 'its first write refused before anything was written')):
    duties.update(CPUFAN=40, SYSFAN=at)
    fans.stuck, fans.asked, held_after, wrote[:] = {'SYSFAN'}, [], [], []
    fanctl.mark_held(['SYSFAN'])
    fanctl._stopping = False
    fanctl.daemon()
    if at == 50:
        ok(wrote == ['CPUFAN'] and held_after == [['SYSFAN', 'CPUFAN']],
           'control taken again, SYSFAN still held and %s: the first write to CPUFAN leaves it in the record (%s)' % (says, held_after))
        ok(sorted(fans.asked[3:]) == ['CPUFAN', 'SYSFAN'] and not os.path.exists(fanctl.HELD), 'and the stop hands both back (%s)' % fans.asked)
    else:
        ok(wrote == ['CPUFAN', 'SYSFAN'] and 'SYSFAN' in fans.asked[3:] and 'SYSFAN' in fanctl.read_json(fanctl.HELD)['channels'],
           '%s: it stays in the record of what an earlier go left held (%s, %s)' % (says, wrote, fanctl.read_json(fanctl.HELD)))
for name, value in kept_two.items():
    setattr(fanctl, name, value)
fanctl.sensors.decide, fanctl.history.note_duty = kept_decide, kept_note
for number, handler in zip((fanctl.signal.SIGTERM, fanctl.signal.SIGINT, fanctl.signal.SIGALRM), real_handlers):
    fanctl.signal.signal(number, handler)
for name, value in kept.items():
    setattr(fanctl, name, value)
fanctl.sensors.read, fanctl._stopping = kept_read, False

shutil.rmtree(WORK, ignore_errors=True)
print('%d failed' % len(FAILED) if FAILED else 'all passed')
sys.exit(1 if FAILED else 0)
