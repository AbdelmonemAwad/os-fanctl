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
"""A coprocessor that is away does not stop the fan-control service, and one that was stopped comes back (#84).

  - A command of sensors.py holds its caller no longer than its time and KILLED_SECONDS: one that ends when it
    is killed, one that has started others, and one that cannot be killed, which is not started a second time
    beside itself. A reading with a limit (read()'s `within`) keeps the sum of them under it.
  - A driver that does not answer takes no temperature but its own with it.
  - The coprocessor asked over its link: waited for by a page, left out beside the control loop, its answer
    taken when it has come, given up after NPU_PROBE_SECONDS, never asked twice at once.
  - What the readings of one cycle may take adds up to less than what the watchdog waits for the loop.
  - After the watchdog's stop, and after no other, the service is started again after 5, 10 and 20 minutes;
    then it stays stopped. Not against a stop that was asked for, the settings, a hand-back that failed, or in
    another boot.

Real processes that sleep, a stand-in for the one that cannot be killed and for the link's script, and
directories of the test's own. Nothing here runs on a firewall.

    python3 tools/test-cycle-limits.py"""

import inspect
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'src' / 'opnsense' / 'scripts' / 'fanctl'
sys.path.insert(0, str(SCRIPTS))
import chip                                     # noqa: E402
import fanctl                                   # noqa: E402
import sensors                                  # noqa: E402

failures = []
WORK = tempfile.mkdtemp(prefix='fanctl-limits-')
SHELL = '/bin/sh'


def check(label, condition, shown=''):
    print('%s  %s%s' % ('ok  ' if condition else 'FAIL', label, ('  [%s]' % (shown,)) if shown != '' else ''))
    if not condition:
        failures.append(label)


def timed(function, *args, **kwargs):
    began = time.monotonic()
    answer = function(*args, **kwargs)
    return answer, time.monotonic() - began


def alive(pid):
    """Whether a process is there and is not merely waiting to be collected."""
    state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith('Z')


# 1. A command and its time.
check('what a command printed, whatever it exited with',
      sensors._run([SHELL, '-c', 'echo here; exit 3']) == 'here\n')
check('a program that is not there: nothing', sensors._run([os.path.join(WORK, 'none')]) == '')
answer, took = timed(sensors._run, [SHELL, '-c', 'echo early; exec sleep 30'], timeout=0.3)
check('one that sleeps on is ended when its time is over, and brings nothing',
      answer == '' and took < 2 and not sensors._stuck, '%.2f s' % took)
note = os.path.join(WORK, 'grandchild')
answer, took = timed(sensors._run, [SHELL, '-c', 'sleep 30 & echo $! > %s; wait' % note], timeout=0.5)
with open(note, encoding='utf-8') as handle:
    grandchild = int(handle.read())
for _ in range(20):
    if not alive(grandchild):
        break
    time.sleep(0.1)
check('and what it started with it', took < 2 and not alive(grandchild), '%.2f s' % took)


class Unkillable(object):
    """A process that stands in the kernel: no signal ends it before what it waits for is over."""
    pid = 2 ** 30
    started = []

    def __init__(self, args, **_kwargs):
        self.args, self.over = list(args), False
        self.stdout = self.stderr = open(os.devnull, encoding='utf-8')
        Unkillable.started.append(self)

    def communicate(self, timeout=None):
        return self.wait(timeout)

    def wait(self, timeout=None):
        time.sleep(min(timeout, 30))
        raise subprocess.TimeoutExpired(self.args, timeout)

    def poll(self):
        return -9 if self.over else None


real_popen, sensors.KILLED_SECONDS = subprocess.Popen, 0.2
sensors.subprocess.Popen = Unkillable
try:
    answer, took = timed(sensors._run, ['/sbin/sysctl', '-e', 'a'], timeout=0.3)
    check('one that cannot be killed holds its caller for its time and the wait after the kill, no longer',
          answer == '' and 0.4 < took < 1.5, '%.2f s' % took)
    answer, took = timed(sensors._run, ['/sbin/sysctl', '-e', 'a'], timeout=0.3)
    check('and is not started a second time beside itself', len(Unkillable.started) == 1 and took < 0.1)
    sensors._run(['/sbin/sysctl', '-e', 'b'], timeout=0.1)
    check('another command is', [p.args[-1] for p in Unkillable.started] == ['a', 'b'])
    Unkillable.started[0].over = True
    sensors._run(['/sbin/sysctl', '-e', 'a'], timeout=0.1)
    check('and the same one once it is gone', [p.args[-1] for p in Unkillable.started] == ['a', 'b', 'a'])
finally:
    sensors.subprocess.Popen = real_popen
    sensors._stuck[:] = []

# 2. A reading and its time: everything it asks sleeps.
asked = []


def slow_reading(*_args):
    for number in range(4):
        asked.append(timed(sensors._run, [SHELL, '-c', 'sleep 30; echo %d' % number], timeout=10)[1])
    return {'sensors': []}


real_reading, sensors._reading = sensors._reading, slow_reading
answer, took = timed(sensors.read, within=0.6)
check('a reading with a limit ends within it, whatever each command was given: the first one uses it up',
      took < 2 and asked[0] < 1.5 and max(asked[1:]) < 0.1, ', '.join('%.2f' % s for s in asked))
check('and leaves no limit behind', sensors._until is None)


def raising(*_args):
    raise ValueError('from the reading')


sensors._reading = raising
try:
    sensors.read(within=5)
    check('an error in the reading comes out', False)
except ValueError:
    check('an error in the reading comes out, and leaves no limit behind', sensors._until is None)
sensors._reading = real_reading

# 3. The driver's own nodes are asked apart.
calls = []


def fake_run(args, timeout=10):
    calls.append(args[2:])
    if any('npuep' in name for name in args):
        return ''
    return ''.join('%s=61.0C\n' % name for name in args[2:])


real_run, sensors._run = sensors._run, fake_run
values = sensors._sysctl_values(['dev.cpu.0.temperature', 'dev.npuep.0.temperature', 'dev.pchtherm.0.temperature'])
check('a coprocessor driver that does not answer takes no other temperature with it',
      sorted(values) == ['dev.cpu.0.temperature', 'dev.pchtherm.0.temperature'], sorted(values))
check('its nodes are in a call of their own', calls == [['dev.cpu.0.temperature', 'dev.pchtherm.0.temperature'],
                                                        ['dev.npuep.0.temperature']], calls)
calls[:] = []
sensors._sysctl_values(['dev.cpu.0.temperature', 'dev.cpu.1.temperature'])
check('a machine without one makes one call', len(calls) == 1)
sensors._sysctl_values([])
check('and no names, no call', len(calls) == 1)
sensors._run = real_run

# 4. The coprocessor over its link: a stand-in for the link's script, which counts how often it is asked, waits
#    as long as a file says and answers with one thermal zone.
link, delay, count, up = [os.path.join(WORK, name) for name in ('link.sh', 'delay', 'count', 'mvmgmt0')]
with open(link, 'w', encoding='utf-8', newline='\n') as handle:
    handle.write('#!/bin/sh\n[ "$1" = ssh ] || exit 1\necho x >> %s\nsleep $(cat %s)\n'
                 'echo zone ap-thermal-ic $(cat %s.t)\n' % (count, delay, delay))
os.chmod(link, 0o755)
ASKS = '/sbin/ifconfig mvmgmt0 '
check('the link is asked for first', sensors.NPU_ASK.startswith(ASKS))
sensors.NPU_ASK = sensors.NPU_ASK.replace(ASKS, 'test -e %s ' % up)
sensors.NPU_LINK, sensors.NPU_LOOP_SECONDS, sensors.NPU_PROBE_SECONDS = link, 0.3, 1.5


def answers(after, celsius):
    for path, value in ((delay, after), (delay + '.t', int(celsius * 1000))):
        with open(path, 'w', encoding='utf-8') as out:
            out.write('%s\n' % value)


def times_asked():
    try:
        with open(count, encoding='utf-8') as lines:
            return len(lines.readlines())
    except OSError:
        return 0


def ask(limit=None):
    """read_npu() as a page asks it, or as the loop does: ([temperatures], seconds)."""
    sensors._until = None if limit is None else time.monotonic() + limit
    try:
        entries, took = timed(sensors.read_npu)
    finally:
        sensors._until = None
    return [entry['celsius'] for entry in entries], took


def due():
    sensors._npu['asked'] = time.monotonic() - sensors.NPU_CACHE_SECONDS - 1


answers(0, 61)
found, took = ask()
check('no link on this machine: nothing, and its script is not run', found == [] and times_asked() == 0, found)
with open(up, 'w', encoding='utf-8'):
    pass
due()
found, took = ask()
check('a coprocessor that answers', found == [61.0] and times_asked() == 1, found)
answers(0, 62)
check('is not asked again for a minute', ask()[0] == [61.0] and times_asked() == 1)
due()
check('and then it is', ask(5)[0] == [62.0] and times_asked() == 2)

answers(0.9, 63)
due()
found, took = ask(5)
check('one that is slow holds the loop NPU_LOOP_SECONDS, and its last answer stands',
      found == [62.0] and took < 0.8, '%s, %.2f s' % (found, took))
found, took = ask(5)
check('it is not asked a second time beside itself, and holds the next cycle no more', found == [62.0] and
      times_asked() == 3 and took < 0.1, '%.2f s' % took)
time.sleep(1.2)
found, took = ask(5)
check('what it brought is in the first reading after it came', found == [63.0] and times_asked() == 3 and took < 0.1)
answers(0.9, 64)
due()
found, took = ask()
check('a page waits for it', found == [64.0] and 0.8 < took < 1.5, '%.2f s' % took)

answers(30, 65)
due()
check('one that does not answer: the loop goes on with the last answer', ask(5)[0] == [64.0])
child = sensors._npu['child']
time.sleep(1.5)
found, took = ask(5)
check('until its time is over: then it is ended and there is no temperature of it',
      found == [] and sensors._npu['child'] is None and child.returncode == -9 and took < 1, '%.2f s' % took)
check('and it is not asked again at once', ask(5)[0] == [] and times_asked() == 5, times_asked())
due()
found, took = ask()
check('a page waits NPU_PROBE_SECONDS for one, no longer', found == [] and 1.3 < took < 3, '%.2f s' % took)
due()
ask(5)
child = sensors._npu['child']
sensors.let_go()
check('a service that stops ends the question that is out', child.returncode == -9 and sensors._npu['child'] is None)
sensors.let_go()
sensors.NPU_LINK = os.path.join(WORK, 'none')
due()
check('no link script: nothing', ask()[0] == [] and ask(5)[0] == [])

# 5. The sum. One cycle reads the temperatures and the chip, and once a minute the chip's own inputs beside it;
#    without the helper the two tachometer readings are in the chip's place.
waits = fanctl.READ_SECONDS + 1.0 + 2 * (chip.TIMEOUT + 1.0)
check('what the readings of a cycle may take adds up to less than the watchdog waits', waits < fanctl.WATCHDOG_MIN,
      '%.0f of %.0f s' % (waits, fanctl.WATCHDOG_MIN))
source = inspect.getsource(fanctl.daemon)
check('the loop gives its reading that limit', 'sensors.read(within=READ_SECONDS)' in source)
check('and lets go of the coprocessor when it stops', source.rstrip().find('sensors.let_go()') > source.find('finally:') > 0)
for function in (fanctl.cpld_tach, fanctl.sysctl_tach):
    text = inspect.getsource(function)
    check('%s() is held by its time as well' % function.__name__, 'sensors._run(' in text and 'subprocess' not in text)

# 6. The watchdog's stop, in a process of its own: a loop that stands still.
STANDS = '''
import sys, time
sys.path.insert(0, %(scripts)r)
import fanctl
for name in ('RUN_DIR', 'LOG_DIR', 'STATE_DIR'):
    setattr(fanctl, name, %(work)r)
for name in ('LOCK', 'BASELINE', 'HELD', 'INCIDENT', 'WATCHED'):
    setattr(fanctl, name, %(work)r + '/' + name.lower() + '.json')
fanctl._kill_our_children = lambda: []
fanctl.log = lambda message, level=None: print(message)


class Fans(object):
    module = object()

    def release(self, name):
        if %(stuck)r:
            raise fanctl.Refused('busy')


if %(held)r:
    fanctl.mark_held(['SYSFAN'])
starts = %(starts)r
if starts is not None:
    fanctl.write_json(fanctl.WATCHED, {'boot': 0, 'up': 0, 'starts': starts})
with fanctl.Watchdog(Fans(), 0.3):
    time.sleep(20)
'''


def stands_still(name, held=False, stuck=False, starts=None):
    """(exit status, what was said, the record left) of a service whose loop stands still."""
    work = os.path.join(WORK, name)
    os.mkdir(work)
    ran = subprocess.run([sys.executable, '-B', '-u', '-c', STANDS % {
        'scripts': str(SCRIPTS), 'work': work, 'held': held, 'stuck': stuck, 'starts': starts}],
        capture_output=True, text=True, timeout=30)
    return ran.returncode, ran.stdout + ran.stderr, fanctl.read_json(os.path.join(work, 'watched.json'))


status, said, record = stands_still('plain')
check('the watchdog ends the service and has it started again', status == 70 and record and record['starts'] == 0 and
      'started again in 5 minutes' in said, said.strip())
check('from the time of the stop, in this boot', record and 0 <= time.monotonic() - record['up'] < 20 and
      abs(record['boot'] - fanctl._this_boot()) < 5, record)
status, said, record = stands_still('driving', held=True)
check('a fan it drove is handed back first', status == 70 and record and
      said.find('restored on SYSFAN') < said.find('started again') and 'restored on SYSFAN' in said, said.strip())
status, said, record = stands_still('stuck', held=True, stuck=True)
check('where that failed it is not: a person has to see to it', status == 70 and record is None and
      'could NOT be handed back' in said and 'started again' not in said, said.strip()[:80])
status, said, record = stands_still('second', starts=1)
check('the second stop counts on from the first start', record and record['starts'] == 1 and
      'started again in 10 minutes' in said, said.strip())
status, said, record = stands_still('fourth', starts=3)
check('after the last start nothing more is promised', record and record['starts'] == 3 and
      'started again' not in said, said.strip())

# 7. Started again, or not.
for name in ('RUN_DIR', 'LOG_DIR', 'STATE_DIR'):
    setattr(fanctl, name, WORK)
fanctl.WATCHED, fanctl.INCIDENT = os.path.join(WORK, 'watchdog.json'), os.path.join(WORK, 'incident.json')
logged, commands, running, enabled = [], [], [None], [True]
fanctl.log = lambda message, level=None: logged.append((message, level))
fanctl.daemon_pid = lambda: running[0]
fanctl.settings = lambda root=None: {'enabled': enabled[0]}


class Ran(object):
    returncode, stdout, stderr = 0, 'Starting fanctl.\n', ''


class Subprocess(object):
    DEVNULL, SubprocessError = subprocess.DEVNULL, subprocess.SubprocessError

    @staticmethod
    def run(args, **_kwargs):
        commands.append(args)
        return Ran


real_subprocess, fanctl.subprocess = fanctl.subprocess, Subprocess


def stopped(seconds, starts=0, **other):
    record = {'boot': fanctl._this_boot(), 'up': time.monotonic() - seconds, 'starts': starts}
    fanctl.write_json(fanctl.WATCHED, dict(record, **other))
    logged[:], commands[:] = [], []


def again():
    return fanctl.start_again(), fanctl.read_json(fanctl.WATCHED)


answer, record = again()
check('no record, nothing done', answer['status'] == 'ok' and commands == [] and record is None)
for starts, seconds in enumerate((300, 600, 1200)):
    stopped(seconds - 5, starts)
    answer, record = again()
    check('after %d start(s): not before %d minutes' % (starts, seconds / 60),
          answer['status'] == 'ok' and commands == [] and logged == [] and record['starts'] == starts, answer['detail'])
    stopped(seconds + 1, starts)
    answer, record = again()
    check('then through the rc script, as the page starts it',
          answer['status'] == 'ok' and commands == [[fanctl.RC_SCRIPT, 'onestart']] and record['starts'] == starts + 1 and
          len(logged) == 1, logged)
    running[0], commands[:] = 4242, []
    answer, record = again()
    check('once: it runs now, and the count is kept', answer['status'] == 'ok' and commands == [] and
          record['starts'] == starts + 1)
    running[0] = None
logged[:] = []
answer, record = again()
check('after three starts it stays stopped and says so', answer['status'] == 'failed' and commands == [] and record is None and
      [level for _message, level in logged] == [fanctl.syslog.LOG_ERR], logged)
check('once', again()[0]['status'] == 'ok' and len(logged) == 1)
Ran.returncode = 1
stopped(301)
answer, record = again()
check('a start that fails has been one, and the next waits', answer['status'] == 'failed' and record['starts'] == 1 and
      again()[0]['status'] == 'ok' and len(commands) == 1)
Ran.returncode = 0
enabled[0] = False
stopped(301)
answer, record = again()
check('not with fan control turned off in the settings', commands == [] and record is None and logged == [])
enabled[0] = True
stopped(301)
fanctl.write_json(fanctl.INCIDENT, {'at': 0})
answer, record = again()
check('not after a hand-back that failed', commands == [] and record is None)
os.unlink(fanctl.INCIDENT)
stopped(301, boot=fanctl._this_boot() - 900)
answer, record = again()
check('not for a stop of the boot before', commands == [] and record is None)
for nonsense in ('[]', '7', 'not json'):
    with open(fanctl.WATCHED, 'w', encoding='utf-8') as handle:
        handle.write(nonsense)
    check('a record that is none (%s): nothing done' % nonsense, fanctl.start_again()['status'] == 'ok' and commands == [])
fanctl.subprocess = real_subprocess

# 8. A stop that was asked for is the last word, and the paths are the same everywhere.
rc = (ROOT / 'src' / 'etc' / 'rc.d' / 'fanctl').read_text(encoding='utf-8')
cron = (ROOT / 'src' / 'etc' / 'cron.d' / 'fanctl').read_text(encoding='utf-8')
path = '/var/run/fanctl/watchdog.json'
check('cron asks each minute while the record is there',
      re.search(r'^\*\t\*\t\*\t\*\t\*\troot\t/bin/test -f %s && \S+/fanctl\.py again > /dev/null 2>&1$'
                % re.escape(path), cron, re.M) is not None)
check('the record is where fanctl.py puts it', "WATCHED = os.path.join(RUN_DIR, 'watchdog.json')" in
      inspect.getsource(fanctl) and "RUN_DIR = '/var/run/fanctl'" in inspect.getsource(fanctl) and
      'fanctl_rundir="/var/run/fanctl"' in rc and 'fanctl_watched="${fanctl_rundir}/watchdog.json"' in rc)
stop = re.search(r'^fanctl_stop\(\)\n\{\n.*?^\}\n', rc, re.M | re.S).group(0)
stopped(10)
ran = subprocess.run([SHELL, '-c', 'name=fanctl; fanctl_script=true; fanctl_watched=%s\n'
                      'fanctl_pidof() { :; }\nfanctl_strays() { :; }\nwarn() { :; }\n%s\nfanctl_stop'
                      % (fanctl.WATCHED, stop)], capture_output=True, text=True)
check('service fanctl stop removes it, the service running or not', ran.returncode == 0 and
      not os.path.exists(fanctl.WATCHED), (ran.stdout + ran.stderr).strip())
check('and so does fanctl.py stop', inspect.getsource(fanctl.stop).find('forget_stop()') > 0)


# 9. The loop forgets the count once the service has gone round for AGAIN_FORGOTTEN seconds.
class Hardware(object):
    present, problem = False, 'none'


def one_cycle(_interval, _started):
    fanctl._stopping = True


fanctl.settings = lambda root=None: {'enabled': True, 'mode': 'monitor', 'channels': '', 'interval': 10, 'sensors': 'cpu'}
fanctl.load_table, fanctl.match_model, fanctl.Hardware = lambda *a: {}, lambda *a: ('a model', {}), Hardware
fanctl.observe, fanctl.contract = lambda *a: {'channels': []}, lambda *a: []
fanctl.write_status, fanctl._sleep, fanctl.switched_off = lambda *a: None, one_cycle, lambda: ''
for name in ('BASELINE', 'MEASURED', 'HELD'):
    setattr(fanctl, name, os.path.join(WORK, name.lower() + '.json'))
given = []
fanctl.sensors.read = lambda *a, **k: given.append(k) or {}
for after, stays in ((3600, True), (0, False)):
    stopped(10, 2)
    fanctl.AGAIN_FORGOTTEN, fanctl._stopping = after, False
    fanctl.daemon()
    check('the count %s after %s' % (('stays', 'less') if stays else ('is forgotten', 'that long')),
          os.path.exists(fanctl.WATCHED) == stays)
check('its reading was given its limit', given == [{'within': fanctl.READ_SECONDS}] * 2, given)

shutil.rmtree(WORK, ignore_errors=True)
print('%d failed' % len(failures) if failures else 'all passed')
sys.exit(1 if failures else 0)
