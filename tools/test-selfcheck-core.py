#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 Abdelmonem Awad <eg2@live.com>
# Origin: os-xgs-npu (https://github.com/AbdelmonemAwad/os-xgs-npu). These lines bind every copy of
# this file and every work made from it or from any part of it, whole or in excerpt: a port, a
# translation into any human or programming language, a rewording, a restructuring or a rewrite, and
# anything an automated system - a machine-learning model, a code or text generator - produces with
# this file or any part of it as its input. Each such work keeps these lines and the BSD-2-Clause
# licence text, as the licence's first condition requires. Removing, shortening or rewording these
# lines, or presenting such a work without them, infringes the author's copyright.
"""The self-check's common part, held to this plugin (os-xgs-npu's tools/selfcheck/test_selfcheck_core.py,
written here by its generate.py: change it there).

What is checked, with stand-ins and no OPNsense:
  - selfcheck_data.json is this plugin's selfcheck.json: its parts, and every check of the plugin's own of
    one of them or of none;
  - the hooks start the check detached at boot and after an update, the hourly look is in cron, configd
    runs it, the installers start it and the removal takes its files;
  - the safe mode: a part goes off on a failed check of its own - after a second look - and only that part,
    comes back on when its checks pass, is switched again where something of it is left, says an error
    while in use and a warning where it is not, a notice at the hourly look, and never fails its caller;
  - a switch that was not done, off or on again, stays due in the record, and the hourly look does it; what a
    switch() asks configd or runs is run again where it was not done, as configctl and a program say it;
  - a part that only warns is never switched off: a failed check of it is in the record and the log, the hourly
    look goes on until it passes, and switch() is called for it then alone;
  - what could not be looked at judges nothing: a check short of time, memory or a library, OPNsense's
    configuration not to be read, an update that began in the middle of the look - every part stays as it is, on or
    off, a warning says so, one line for all of it, an error for each part after a day, and the hourly look goes on;
    and the look is made by a process started anew;
  - a record that is not there, is empty or was cut short is no word that all is well: the hourly look looks. Where the
    record cannot be written what failed is said all the same, no switch is run whose change the record does not have,
    and the hourly look goes on until it can be;
  - a look whose plugin was removed while it waited or looked writes, switches and says nothing, nor does one that
    is all that a package from before it left of the plugin: that one takes away its record;
  - what fails while something is away is in doubt, and has failed once every look for PATIENCE seconds saw it; a
    rule written wrong, and a hook that ends PHP, have failed at once;
  - after the packages of an update, base and kernel still to come, an early look at what they alone decide
    switches off what they broke, and nothing on;
  - the contract read on a made-up firewall: each section, an entry missing failing its own part;
  - the firewall dry run's judgement on lines as OPNsense 26.7's Rule::ruleToText() writes them (rendered by
    opnsense/core 26.7's own classes): a table, an address, an interface, the action, the direction or
    quick lost is a failure, a rule commented out is not - but every block rule of a direction commented
    out is, unless only because its interface is not there;
  - with PHP, where there is one: the warning in OPNsense's status, the hook's reading of the record, and
    the probe through a stand-in of the firewall's plugin system: its dry run, and what stands of its answer where
    PHP ends in the middle of it.

    python3 tools/test-selfcheck-core.py
"""
import ast
import errno
import fcntl
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = json.load(open(os.path.join(ROOT, 'selfcheck.json'), encoding='utf-8'))
SCRIPTS = os.path.join(ROOT, 'src', 'opnsense', 'scripts', CONF['scripts'])
sys.path.insert(0, SCRIPTS)
import selfcheck_core as core                                            # noqa: E402

FAILED = []


def ok(cond, what):
    print('%s %s' % ('ok  ' if cond else 'FAIL', what))
    if not cond:
        FAILED.append(what)


def read(*path):
    with open(os.path.join(ROOT, *path), encoding='utf-8') as handle:
        return handle.read()


def src(path):
    """/usr/local/X as src/X."""
    return os.path.join(ROOT, 'src', path[len('/usr/local/'):])


DATA = json.loads(read('src', 'opnsense', 'scripts', CONF['scripts'], 'selfcheck_data.json'))
S = '/usr/local/opnsense/scripts/%s/selfcheck.py' % CONF['scripts']

# ---------------------------------------------------------------------------- the plugin's settings
ok(DATA['plugin'] == CONF['plugin'] and DATA['tag'] == CONF['tag'], 'the data names this plugin and its program')
ok(sorted(DATA['parts']) == sorted(CONF['parts']), 'the data has selfcheck.json\'s parts')
WARNS = sorted(p for p, about in CONF['parts'].items() if about.get('warn'))
GOES_OFF = sorted(p for p in CONF['parts'] if p not in WARNS)
ok((DATA.get('warn') or []) == WARNS, 'and which of them only warn: %s' % (', '.join(WARNS) or 'none'))
ok(all(e['part'] is None or e['part'] in CONF['parts'] for e in DATA['opnsense']),
   'every contract entry is of a part, or of none')
plugin = importlib.import_module('selfcheck')
ok(plugin.core is core if hasattr(plugin, 'core') else True, 'selfcheck.py uses this core')
own = [(cid, part) for cid, part, _f, _e in core.CHECKS]
ok(all(part is None or part in CONF['parts'] for _cid, part in own), 'every check of the plugin\'s is of a part, or of none')
ok(len({cid for cid, _part in own}) == len(own), 'no two checks of the plugin\'s share an id')
ok(not {cid for cid, _part in own} & {'rules-render', 'model', 'own-files', 'services', 'opnsense'} and
   not any(cid.startswith('opnsense-') for cid, _part in own), 'no check of the plugin\'s takes a common one\'s id')
for name in ('switch', 'residue', 'in_use', 'judge_rules'):
    ok(getattr(plugin, name, None) is None or callable(getattr(plugin, name)), 'selfcheck.py\'s %s, where it has one, is a function' % name)
for path in DATA['own']:
    ok(os.path.exists(src(path)), 'the data\'s own file %s is in src/' % path)
beside = {name[:-3] for name in os.listdir(SCRIPTS) if name.endswith('.py')} - {'selfcheck_core'}
at_top = {name for node in ast.parse(read('src', 'opnsense', 'scripts', CONF['scripts'], 'selfcheck.py')).body
          for name in ([a.name for a in node.names] if isinstance(node, ast.Import) else
                       [node.module] if isinstance(node, ast.ImportFrom) else [])}
ok(not beside & at_top, 'no module of the plugin\'s own is imported at selfcheck.py\'s top, where one that does not load '
   'would end the look unsaid - core.own() gives it: %s' % (', '.join(sorted(beside & at_top)) or 'none'))

# ------------------------------------------------------------------------ where it is started from
starts = sorted(f for f in os.listdir(os.path.join(ROOT, 'src', 'etc', 'rc.syshook.d', 'start')) if f.endswith('-selfcheck'))
updates = sorted(f for f in os.listdir(os.path.join(ROOT, 'src', 'etc', 'rc.syshook.d', 'update')) if f.endswith('-selfcheck'))
ok(len(starts) == 1 and '/usr/sbin/daemon -f "${S}" --after boot --wait' in read('src', 'etc', 'rc.syshook.d', 'start', starts[0])
   and 'S=%s' % S in read('src', 'etc', 'rc.syshook.d', 'start', starts[0]), 'the boot hook starts it detached, waiting')
ok(len(updates) == 1 and '/usr/sbin/daemon -f "${S}" --after update --wait' in read('src', 'etc', 'rc.syshook.d', 'update', updates[0]),
   'the update hook starts it detached, waiting')
cron = read('src', 'etc', 'cron.d', '%s-selfcheck' % CONF['scripts'])
ok(re.search(r'^\d+ \* \* \* \* root %s --after recheck ' % re.escape(S), cron, re.M) is not None, 'cron looks again every hour')
actions = read('src', 'opnsense', 'service', 'conf', 'actions.d', 'actions_%s.conf' % CONF['scripts'])
ok(re.search(r'^\[selfcheck\]\ncommand:%s\n' % re.escape(S), actions, re.M) is not None, 'configctl %s selfcheck runs it' % CONF['scripts'])
install = read('install', 'install.sh')
ok('/usr/sbin/daemon -f %s --after install --wait > /dev/null 2>&1 || true' % S in install, 'install.sh starts it, and cannot fail on it')
laid = max(install.find('\ncp -R "${HERE}/src/" /usr/local/'), install.find('\nsh "${HERE}/install/copy-files.sh" "${HERE}/src" /usr/local/ '))
ok(0 < laid < install.index('/usr/sbin/daemon -f %s' % S), 'install.sh starts it after the files are laid down')
post = read('pkg', 'post-install.sh')
ok('/usr/sbin/daemon -f %s --after install --wait > /dev/null 2>&1 || true' % S in post, 'the package\'s post-install starts it')
uninstall = read('install', 'uninstall.sh')
for path in ('/usr/local/etc/rc.syshook.d/start/' + starts[0], '/usr/local/etc/rc.syshook.d/update/' + updates[0],
             '/usr/local/etc/cron.d/%s-selfcheck' % CONF['scripts'],
             '/usr/local/opnsense/mvc/app/library/OPNsense/System/Status/%sStatus.php' % CONF['status']):
    ok(path in uninstall, 'uninstall.sh removes %s' % path)

# ------------------------------------------------------------------------------- the safe mode
WORK = tempfile.mkdtemp(prefix='selfcheck-core-')
sys.path.append(WORK)
with open(os.path.join(WORK, 'sc_whole.py'), 'w') as h:
    h.write('ANSWER = 42\n')
with open(os.path.join(WORK, 'sc_needs.py'), 'w') as h:
    h.write('import sc_left_out_of_python\n')
ok(core.own('sc_whole').ANSWER == 42, 'own(): a module of the plugin\'s own that loads is that module')
r = core.results_of('x', 'a', lambda: core.own('sc_needs').anything())
ok(r['ok'] is False and 'sc_needs.py not loaded' in r['reason'] and 'sc_left_out_of_python' in r['reason'],
   'own(): one that does not load fails the check that uses it, and says why: %s' % r['reason'])
with open(os.path.join(WORK, 'sc_library.py'), 'w') as h:
    h.write('raise ImportError(\'Shared object "libssl.so.17" not found, required by "_ssl.cpython-313.so"\', name="_ssl",\n'
            '                  path="/usr/local/lib/python3.13/lib-dynload/_ssl.cpython-313.so")\n')
r = core.results_of('x', 'a', lambda: core.own('sc_library').anything())
ok(r['ok'] is None and r['doubt'] is True and 'libssl.so.17' in r['reason'], 'own(): one that needs a library that is away is in doubt: %s' % r['reason'])
sys.path.remove(WORK)


# ----------------------------------------------------------------------------- a check that has no answer
def raising(e):
    def stops():
        raise e
    return core.results_of('x', 'a', stops)['ok']


ok([raising(e) for e in (core.Unlooked('no'), subprocess.TimeoutExpired('x', 9), MemoryError(), OSError(errno.ENOSPC, 'full'),
                         BlockingIOError(errno.EAGAIN, 'no process'), OSError(errno.EROFS, 'reads only'))] == [None] * 6,
   'a check that stops for want of time, memory, room or a disk that writes has no answer')
ok([raising(e) for e in (ValueError('x'), FileNotFoundError(errno.ENOENT, 'gone'), PermissionError(errno.EACCES, 'no'),
                         ModuleNotFoundError('left out', name='x'), ImportError('cannot import name', path='/x/y.py'))] == [False] * 5,
   'one that stops for another reason is failed: what it looks at is not there, or not as it was')


def looks(code, timeout=20):
    """What look() says of a program of these few lines of Python's."""
    try:
        return core.look([sys.executable, '-c', code], timeout=timeout).stdout
    except core.Unlooked as e:
        return str(e)


ok(looks('print(7)') == '7\n', 'look(): a program that ends, its run given back')
ok('did not end within 1 seconds' in looks('import time; time.sleep(60)', timeout=1), 'look(): one that does not end in time has no answer')
ok('ended by signal 9' in looks('import os; os.kill(os.getpid(), 9)'), 'look(): nor has one the kernel ended')
LINKER = 'ld-elf.so.1: Shared object "libndpi.so.4" not found, required by "ndpiReader"'
ok('was not started: ' + LINKER in looks('import sys; sys.exit(%r)' % LINKER), 'look(): nor one the run-time linker did not start')
ok(looks('import sys; print(8); sys.stderr.write(%r)' % LINKER) == '8\n' and looks('import sys; print(9); sys.exit("no such rule")') == '9\n',
   'look(): a program that says the same and goes on, and one that ends with a status of its own, have answered')
try:
    core.look([os.path.join(WORK, 'no-such-program')])
    ok(False, 'look(): one that is not there is an error')
except FileNotFoundError:
    ok(True, 'look(): one that is not there is an error')
ok([type(core.results_of('x', 'a', f).get('doubt')) for f in (
    lambda: core.look([sys.executable, '-c', 'import sys; sys.exit(%r)' % LINKER]), lambda: core.look([sys.executable, '-c', 'import os; os.kill(os.getpid(), 11)']),
    lambda: core.look([sys.executable, '-c', 'import os; os.kill(os.getpid(), 9)']), lambda: core.look([sys.executable, '-c', 'import time; time.sleep(60)'], timeout=1),
    lambda: core.answer(ImportError('x', path='/x/_y.so')), lambda: core.answer(MemoryError()))] == [bool, bool, type(None), type(None), bool, type(None)],
   'a library that is away and a program that crashed are in doubt; one the kernel or the time ended, and want of memory, are not')
LOGGED = []
SWITCHED = []


class Fake:
    """A plugin of two parts that are switched off and one, c, that only warns, its checks answering as told."""
    answers = {}
    left = set()
    uses = {}

    @staticmethod
    def switch(part, now_off):
        SWITCHED.append((part, now_off))

    @staticmethod
    def residue(part):
        return part in Fake.left

    @staticmethod
    def in_use():
        return Fake.uses


def fake_core():
    core._data = {'plugin': 'os-fake', 'tag': 'fake', 'state_dir': WORK, 'record': os.path.join(WORK, 'selfcheck.json'),
                  'parts': {'a': 'part a', 'b': 'part b', 'c': 'part c'}, 'warn': ['c'], 'opnsense': [], 'own': [],
                  'services': False}
    core.PLUGIN = Fake
    core.CHECKS[:] = []
    for cid, part in (('a1', 'a'), ('a2', 'a'), ('b1', 'b'), ('c1', 'c'), ('w1', None)):
        core.check(cid, part)(lambda cid=cid: Fake.answers.get(cid, ''))
    core.check('e1', None, error=True)(lambda: Fake.answers.get('e1', ''))
    core.log = lambda priority, message: LOGGED.append((priority, message))
    core.RECHECK_DELAY = 0
    core.SHARED_LOCK = os.path.join(WORK, 'shared.lock')
    core.probe = lambda: {}
    core.away = lambda: ''
    core.quiet = lambda after=None: True
    core.anew = core.looked             # the look in this process, not in one started for it


fake_core()
import syslog                                                            # noqa: E402
ERR, WARN, NOTE = syslog.LOG_ERR, syslog.LOG_WARNING, syslog.LOG_NOTICE

r = core.selfcheck('boot', now=1000)
ok(r['off'] == {} and SWITCHED == [] and os.path.exists(os.path.join(WORK, 'selfcheck.json')),
   'all checks passing: nothing off, nothing switched, the record written')

Fake.answers = {'a2': 'gone'}
LOGGED.clear()
r = core.selfcheck('update', now=2000)
ok(list(r['off']) == ['a'] and r['off']['a']['checks'] == ['a2'] and r['off']['a']['since'] == 2000, 'a failed check of a part switches that part off')
ok(SWITCHED == [('a', True)] and r['entered'] == ['a'], 'only that part is switched, now')
ok(any(p == ERR and 'part a switched off: a2 failed: gone' in m for p, m in LOGGED), 'an error line names the part, the check and why')
ok(core.off('a') is not None and core.off('b') is None, 'the record says a is off and b is not')

calls = []
original = core.checks


def flaky(only=None):
    """The checks, a second look at any of them passing."""
    calls.append(only)
    if only:
        return [dict(x, ok=True, reason='') for x in original(only)]
    return original(only)


core.checks = flaky
Fake.answers = {'a1': 'still'}
SWITCHED.clear()
r = core.selfcheck('boot', now=3000)
ok(calls == [None] and 'a' in r['off'] and r['off']['a']['since'] == 2000 and SWITCHED == [],
   'a failure of a part already off is not looked at twice, and keeps its since')
Fake.answers = {'b1': 'once'}
calls.clear()
r = core.selfcheck('boot', now=3100)
core.checks = original
ok(calls == [None, {'b1'}] and 'b' not in r['off'], 'a failure of a part that is on is looked at again, and a pass then stands')
ok(('a', False) in SWITCHED and r['left'] == ['a'], 'a part whose checks all pass comes back on')

Fake.answers = {'b1': 'broken'}
Fake.uses = {'b': False}
LOGGED.clear()
SWITCHED.clear()
r = core.selfcheck('boot', now=4000)
ok('b' in r['off'] and r['off']['b']['in_use'] is False, 'a part not in use goes off all the same, marked so')
ok(any(p == WARN and 'not in use' in m for p, m in LOGGED) and not any(p == ERR for p, m in LOGGED),
   'a part not in use is a warning, not an error')
LOGGED.clear()
r = core.selfcheck('recheck', now=4500)
ok([p for p, m in LOGGED if m.startswith('part b')] == [NOTE] and r['in_use']['b'] is False,
   'the hourly look at a part still off and not in use is a notice, the warning not said again')
Fake.uses = {}
LOGGED.clear()
r = core.selfcheck('recheck', now=5000)
ok(r['off']['b']['since'] == 4000 and [p for p, m in LOGGED if m.startswith('part b')] == [ERR],
   'the hourly look at a part still off keeps its since, and says once the error of a part now in use')
LOGGED.clear()
r = core.selfcheck('recheck', now=5100)
ok([p for p, m in LOGGED if m.startswith('part b')] == [NOTE], 'the next hourly look at it is a notice')

Fake.left = {'b'}
SWITCHED.clear()
core.selfcheck('boot', now=6000)
ok(SWITCHED == [('b', True)], 'a part still off with something of it left is switched off again')
Fake.left = set()

# a switch that was not done: due in the record, and done by a later look
DUE = []


def refuses(part, now_off):
    """A switch() whose step was not done, and what the record names as due while it runs."""
    DUE.append((part, now_off, core.record().get('due')))
    raise RuntimeError('configd socket missing')


switches = Fake.switch
Fake.switch = staticmethod(refuses)
Fake.answers = {}
LOGGED.clear()
r = core.selfcheck('recheck', now=6100)
ok(r['off'] == {} and r['due'] == {'b': 6100} and core.record()['due'] == {'b': 6100},
   'a part back on whose switch was not done is due in the record')
ok(DUE == [('b', False, {'b': 6100})], 'and was due there before its switch ran, for a run cut short')
ok([m for p, m in LOGGED if p == ERR] == ['part b not switched on now, the next hour tries again: configd socket missing']
   and not any('switched on again' in m for p, m in LOGGED), 'an error line says so, and nothing says that it is on again')
ok(any(m.endswith('; its switch not done yet: part b') for p, m in LOGGED), 'the last line of the look names it')
printed = []
core.print = lambda *a, **k: printed.append(json.loads(a[0]))
core.quiet = lambda after=None: True
core.main(['--after', 'recheck'], Fake)
ok(DUE[1:] == [('b', False, {'b': 6100})] and printed[-1].get('due') == {'b': 6100},
   'the hourly look goes on with nothing off, tries it again and keeps when it was first due')
Fake.switch = switches
SWITCHED.clear()
LOGGED.clear()
core.main(['--after', 'recheck'], Fake)
ok(SWITCHED == [('b', False)] and core.record()['due'] == {}, 'once it can be done the hourly look does it, and nothing is due')
ok(any(p == NOTE and m == 'part b: switched on again now, which an earlier look could not do' for p, m in LOGGED), 'and says so')
core.main(['--after', 'recheck'], Fake)
ok(printed[-1] == {'message': 'nothing switched off'}, 'after which the hourly look reads its record and ends')
Fake.answers = {'b1': 'broken'}
Fake.switch = staticmethod(refuses)
core.selfcheck('boot', now=6200)
Fake.answers = {}
core.selfcheck('recheck', now=6220)
Fake.answers = {'b1': 'broken'}
Fake.switch = switches
LOGGED.clear()
r = core.selfcheck('recheck', now=6240)
ok('b' in r['off'] and r['due'] == {} and not any('earlier look' in m for p, m in LOGGED),
   'one that goes off again while switching it on was due: said as switched off, not as what an earlier look could not do')
Fake.answers = {}
core.selfcheck('recheck', now=6260)


class Cut(BaseException):
    pass


def cut_short(part, now_off):
    raise Cut


Fake.answers = {'b1': 'broken'}
Fake.switch = staticmethod(cut_short)
LOGGED.clear()
try:
    core.selfcheck('boot', now=6280)
except Cut:
    pass
ok([m for p, m in LOGGED if p == ERR] == ['part b switched off: b1 failed: broken'] and core.record()['due'] == {'b': 6280},
   'what failed is said before the switches: a look that ends in one has said it, and left it due')
del Fake.switch
Fake.answers = {}
r = core.selfcheck('recheck', now=6290)
ok(r['off'] == {} and r['due'] == {}, 'a plugin with no switch(): nothing to do, and nothing due')
Fake.answers = {'b1': 'broken'}
Fake.switch = staticmethod(refuses)
core.selfcheck('boot', now=6295)
LOGGED.clear()
core.selfcheck('recheck', now=6297)
ok((NOTE, 'part b to be switched off, not done yet: b1 failed: broken') in LOGGED,
   'the hourly look does not call a part off whose switch is not done')
Fake.switch = switches
SWITCHED.clear()
r = core.selfcheck('recheck', now=6300)
ok(SWITCHED == [('b', True)] and r['due'] == {} and 'b' in r['off'],
   'a part gone off whose switch was not done is switched off by the next look, with nothing of it seen left')
Fake.left = {'b'}
Fake.switch = staticmethod(refuses)
r = core.selfcheck('recheck', now=6400)
ok(r['due'] == {'b': 6400} and core.record()['due'] == {'b': 6400}, 'and so is one that something is left of')
Fake.left = set()
Fake.switch = switches
Fake.answers = {}
SWITCHED.clear()
r = core.selfcheck('boot', now=6500)
ok(SWITCHED == [('b', False)] and r['off'] == {} and r['due'] == {}, 'one still due that comes back on is switched on, once')
del core.print
importlib.reload(core)
fake_core()


# a part that only warns
def said_of_c():
    return [(p, m) for p, m in LOGGED if m.startswith('part c')]


Fake.answers = {'c1': 'gone', 'a1': 'gone too'}
Fake.uses = {}
SWITCHED.clear()
LOGGED.clear()
r = core.selfcheck('update', now=6600)
ok(list(r['off']) == ['a'] and SWITCHED == [('a', True)] and list(r['due']) == [] and r['failing'] == {
    'c': {'since': 6600, 'checks': ['c1'], 'opnsense': r['opnsense'], 'in_use': True}},
   'a failed check of a part that only warns switches nothing off; the record has it under "failing"')
ok(said_of_c() == [(ERR, 'part c, nothing switched off: c1 failed: gone')] and
   LOGGED[-1][1].endswith('switched off: part a; only warned of: part c'), 'an error line says it, and the last line of the look')
ok(core.off('c') is None and 'c' not in (core.record().get('off') or {}), 'its code finds it on')
Fake.answers = {'c1': 'gone'}
core.selfcheck('boot', now=6610)
calls.clear()
core.checks = flaky
SWITCHED.clear()
LOGGED.clear()
r = core.selfcheck('recheck', now=6620)
ok(calls == [None] and r['failing']['c']['since'] == 6600 and SWITCHED == [] and
   said_of_c() == [(NOTE, 'part c, a check still failing: c1 failed: gone')],
   'the hourly look at it: not looked at twice, since when kept, a notice alone')
Fake.answers = {}
SWITCHED.clear()
LOGGED.clear()
r = core.selfcheck('boot', now=6630)
ok(r['failing'] == {} and r['due'] == {} and SWITCHED == [('c', False)] and said_of_c() == [(NOTE, 'part c: its checks pass again')],
   'its checks passing again: said, and switch() called once, as for a part back on')
Fake.answers = {'c1': 'once'}
calls.clear()
LOGGED.clear()
r = core.selfcheck('boot', now=6640)
core.checks = original
ok(calls == [None, {'c1'}] and r['failing'] == {} and said_of_c() == [], 'a failure that a second look does not see warns of nothing')
Fake.answers = {'c1': 'gone'}
Fake.uses = {'c': False}
LOGGED.clear()
r = core.selfcheck('boot', now=6650)
ok(r['failing']['c']['in_use'] is False and said_of_c() == [(WARN, 'part c, not in use, nothing switched off: c1 failed: gone')],
   'one not in use: a warning, marked so in the record')
Fake.uses = {}
printed = []
core.print = lambda *a, **k: printed.append(json.loads(a[0]))
core.quiet = lambda after=None: True
LOGGED.clear()
core.main(['--after', 'recheck'], Fake)
ok('c' in printed[-1].get('failing', {}) and [p for p, m in said_of_c()] == [ERR],
   'the hourly look goes on while it fails, and says the error of a part now in use')
Fake.answers = {}
Fake.switch = staticmethod(refuses)
LOGGED.clear()
core.main(['--after', 'recheck'], Fake)
ok(printed[-1]['failing'] == {} and list(printed[-1]['due']) == ['c'] and said_of_c() == [
    (ERR, 'part c: not done now, the next hour tries again: configd socket missing'), (NOTE, 'part c: its checks pass again')],
   'what its passing starts not done: an error line, and due')
Fake.answers = {'c1': 'gone'}
DUE.clear()
LOGGED.clear()
core.main(['--after', 'recheck'], Fake)
ok(DUE == [] and printed[-1]['due'] == {} and 'c' in printed[-1]['failing'] and [p for p, m in said_of_c()] == [ERR],
   'failing again meanwhile: nothing is due, and nothing is run')
Fake.answers = {}
core.main(['--after', 'recheck'], Fake)
Fake.switch = switches
SWITCHED.clear()
LOGGED.clear()
core.main(['--after', 'recheck'], Fake)
ok(SWITCHED == [('c', False)] and printed[-1]['due'] == {} and
   said_of_c() == [(NOTE, 'part c: done now, which an earlier look could not do')], 'done by a later look, which says so')
core.main(['--after', 'recheck'], Fake)
ok(printed[-1] == {'message': 'nothing switched off'}, 'after which the hourly look reads its record and ends')
core.save(core.record_path(), {'off': {'c': {'since': 6000, 'checks': ['c1'], 'in_use': True}}, 'due': {}})
Fake.answers = {'c1': 'gone'}
SWITCHED.clear()
LOGGED.clear()
r = core.selfcheck('install', now=6700)
ok(r['off'] == {} and list(r['failing']) == ['c'] and SWITCHED == [('c', False)] and
   (NOTE, 'part c switched on again: a failed check of it only warns') in LOGGED,
   'one that was switched off before it only warned is switched on again, its check failing or not')
core.save(core.record_path(), {'off': {'c': {'since': 6000, 'checks': ['c1'], 'in_use': True}}, 'due': {}})
Fake.switch = staticmethod(refuses)
r = core.selfcheck('install', now=6701)
r = [r['due'], core.selfcheck('recheck', now=6702)['due']]
Fake.switch = switches
SWITCHED.clear()
LOGGED.clear()
ok(r == [{'c': 6701}, {'c': 6701}] and core.selfcheck('recheck', now=6703)['due'] == {} and SWITCHED == [('c', False)] and
   (NOTE, 'part c: switched on again now, which an earlier look could not do') in LOGGED,
   'where that was not done it stays due while the check goes on failing, until a look does it')
Fake.answers = {}
core.selfcheck('recheck', now=6710)
core.save(core.record_path(), {'off': {}, 'failing': {'a': {'since': 6000, 'checks': ['a1'], 'in_use': True}}, 'due': {}})
Fake.answers = {'a1': 'once'}
calls.clear()
core.checks = flaky
r = core.selfcheck('install', now=6720)
core.checks = original
ok(calls == [None, {'a1'}] and r['off'] == {}, 'one that only warned before is looked at twice, as any part that is on, before it goes off')
Fake.answers = {}
del core.print
importlib.reload(core)
fake_core()

# --------------------------------------------------------------------------- nothing judged without an answer
UNSEEN = set()
DOUBTED = set()


def unseeing():
    """The checks, those named in UNSEEN raising that they could not look, those in DOUBTED that what they need is away."""
    def look_or_not(cid):
        if cid in UNSEEN:
            raise core.Unlooked('no memory')
        if cid in DOUBTED:
            raise core.Doubt('its library is away')
        return Fake.answers.get(cid, '')
    core.CHECKS[:] = [(cid, part, lambda cid=cid: look_or_not(cid), error) for cid, part, _f, error in core.CHECKS]


def levels(start):
    return [p for p, m in LOGGED if m.startswith(start)]


def afresh():
    """No record, nothing logged, nothing switched."""
    if os.path.exists(core.record_path()):
        os.remove(core.record_path())
    LOGGED.clear()
    SWITCHED.clear()


unseeing()
afresh()
Fake.answers, Fake.uses, UNSEEN = {}, {}, {'a1', 'w1'}
r = core.selfcheck('boot', now=10000)
ok(r['off'] == {} and SWITCHED == [] and list(r['unlooked']) == ['a'] and 'no memory' in r['unlooked']['a']['reason'],
   'a part one of whose checks has no answer stays on, and the record says what was not looked at')


def unseen_lines():
    return [(p, m) for p, m in LOGGED if 'could not be looked at' in m]


ok(unseen_lines() == [(WARN, 'part a, w1 could not be looked at, nothing is changed: a1: no memory; w1: no memory; the next hour looks again')]
   and not levels('part a switched'), 'said as one warning, that of no part with it: %s' % unseen_lines())
ok('5 checks' not in LOGGED[-1][1] and ', 2 without an answer; switched off: nothing' in LOGGED[-1][1], 'and counted in the last line: %s' % LOGGED[-1][1])
LOGGED.clear()
core.selfcheck('recheck', now=10050)
ok(unseen_lines() == [(NOTE, 'part a, w1 could not be looked at, nothing is changed, still: a1: no memory; w1: no memory')],
   'the hourly look says it again as one notice: %s' % unseen_lines())
LOGGED.clear()
r = core.selfcheck('recheck', now=10000 + core.LONG)
ok(unseen_lines() == [(ERR, 'part a could not be looked at, nothing is changed, for 24 hours now: a1: no memory'),
                      (NOTE, 'w1 could not be looked at, still: no memory')] and r['unlooked']['a']['since'] == 10000,
   'lasting a day it is an error: %s' % unseen_lines())
LOGGED.clear()
core.selfcheck('recheck', now=10000 + core.LONG + 3600)
ok([p for p, m in unseen_lines()] == [NOTE], 'once')
LOGGED.clear()
core.selfcheck('boot', now=10000 + core.LONG + 3700)
ok([(p, m.split(' could')[0]) for p, m in unseen_lines()] == [(WARN, 'w1'), (NOTE, 'part a')],
   'one of no part is a warning at each look but the hourly ones: %s' % unseen_lines())
UNSEEN = {'a1', 'b1'}
LOGGED.clear()
core.selfcheck('recheck', now=10000 + core.LONG + 3800)
ok([(p, m.split(' could')[0]) for p, m in unseen_lines()] == [(WARN, 'part b'), (NOTE, 'part a')],
   'another part that begins is a warning beside the notice: %s' % unseen_lines())
UNSEEN = {'a1'}
core.selfcheck('recheck', now=10000 + core.LONG + 3900)
printed = []
core.print = lambda *a, **k: printed.append(json.loads(a[0]))
core.main(['--after', 'recheck'], Fake)
ok('a' in printed[-1].get('unlooked', {}), 'the hourly look goes on while there is one')
UNSEEN.clear()
core.main(['--after', 'recheck'], Fake)
core.main(['--after', 'recheck'], Fake)
ok(printed[-1] == {'message': 'nothing switched off'}, 'once it can be looked at the hourly look ends')
UNSEEN = {'w1', 'e1'}
LOGGED.clear()
r = core.selfcheck('boot', now=10090)
ok(unseen_lines() == [(WARN, 'w1, e1 could not be looked at: w1: no memory; e1: no memory')] and r['unlooked'] == {},
   'those of no part alone: said, and not waited for: %s' % unseen_lines())
UNSEEN = {'w1'}
LOGGED.clear()
core.selfcheck('boot', now=10095)
ok(unseen_lines() == [(WARN, 'w1 could not be looked at: no memory')], 'one of them alone: its reason without its name again')
afresh()
UNSEEN = {'a1', 'b1', 'w1'}
core.selfcheck('boot', now=20000)
LOGGED.clear()
core.selfcheck('recheck', now=20000 + core.LONG)
ok(unseen_lines() == [(ERR, 'part a could not be looked at, nothing is changed, for 24 hours now: a1: no memory'),
                      (ERR, 'part b could not be looked at, nothing is changed, for 24 hours now: b1: no memory'),
                      (NOTE, 'w1 could not be looked at, still: no memory')],
   'two parts of it for a day: an error for each, with its own reason: %s' % unseen_lines())
afresh()
Fake.answers, UNSEEN = {}, {'a1', 'w1'}
no_memory, core.Unlooked.__str__ = core.Unlooked.__str__, lambda self: 'x' * 1300
LOGGED.clear()
r = core.selfcheck('boot', now=10097)
core.Unlooked.__str__ = no_memory
ok([len(m) < 1400 and '...; the next hour' in m for p, m in unseen_lines()] == [True] and len(r['unlooked']['a']['reason']) > 1300,
   'a line as long as the log takes it, and the record has the reason whole')
UNSEEN = set()
core.selfcheck('recheck', now=10098)
Fake.uses, UNSEEN = {'a': False}, {'a1'}
r = core.selfcheck('boot', now=10100)
ok(r['unlooked'] == {}, 'what a part not in use could not look at is not waited for')
Fake.uses, UNSEEN = {}, {'a1'}
Fake.answers = {'a2': 'gone'}
afresh()
r = core.selfcheck('boot', now=10200)
ok(r['off']['a']['checks'] == ['a2'] and SWITCHED == [('a', True)], 'a failed check beside one with no answer switches the part off')
Fake.answers = {}
SWITCHED.clear()
r = core.selfcheck('recheck', now=10300)
ok(r['off']['a']['since'] == 10200 and r['off']['a']['checks'] == ['a2'] and SWITCHED == [] and r['left'] == [],
   'a part that is off does not come back on while one of its checks has no answer')
UNSEEN.clear()
r = core.selfcheck('recheck', now=10400)
ok(r['off'] == {} and SWITCHED == [('a', False)], 'and does once all of them pass')
Fake.answers = {'c1': 'gone'}
core.selfcheck('boot', now=10500)
Fake.answers, UNSEEN = {}, {'c1'}
SWITCHED.clear()
r = core.selfcheck('recheck', now=10600)
ok(r['failing']['c']['since'] == 10500 and SWITCHED == [], 'the same for one that only warns')
UNSEEN.clear()
core.selfcheck('recheck', now=10700)
original = core.checks


def then_unseen(only=None):
    """The checks, a second look at any of them without an answer."""
    return [dict(x, ok=None, reason='killed') for x in original(only)] if only else original(only)


core.checks = then_unseen
Fake.answers = {'b1': 'broken'}
SWITCHED.clear()
r = core.selfcheck('boot', now=10800)
ok(r['off'] == {} and SWITCHED == [] and list(r['unlooked']) == ['b'], 'a failure the second look has no answer to switches nothing off')
asked = []
core.checks = lambda only=None: asked.append(only) or original(only)
Fake.answers, UNSEEN = {}, {'a1'}
core.selfcheck('boot', now=10900)
ok(asked == [None], 'one with no answer is not asked again at once: a failure then would be its first')
UNSEEN.clear()
core.checks = original

# what fails while something is away: in doubt, and failed once every look for PATIENCE seconds has seen it
P = core.PATIENCE
afresh()
Fake.answers, DOUBTED = {}, {'a1'}
r = core.selfcheck('boot', now=20000)
ok(r['off'] == {} and SWITCHED == [] and r['doubts'] == {'a1': 20000} and 'its library is away' in r['unlooked']['a']['reason'],
   'a failure that something away may be the reason of is in doubt: its part stays on, the record says since when')
r = core.selfcheck('recheck', now=20000 + P - 1)
ok(r['off'] == {} and r['doubts'] == {'a1': 20000}, 'and still so before %d hours have gone' % (P // 3600))
UNSEEN, DOUBTED = {'a1'}, set()
r = core.selfcheck('recheck', now=20000 + P)
ok(r['off'] == {} and r['doubts'] == {'a1': 20000}, 'a look short of memory in between neither ends it nor counts')
UNSEEN, DOUBTED = set(), {'a1'}
LOGGED.clear()
r = core.selfcheck('recheck', now=20001 + P)
ok(list(r['off']) == ['a'] and r['off']['a']['checks'] == ['a1'] and SWITCHED == [('a', True)] and
   any(p == ERR and 'its library is away (so at every look for %d hours)' % (P // 3600) in m for p, m in LOGGED),
   'in doubt at every look for that long it has failed: the part goes off, and the log says why')
SWITCHED.clear()
r = core.selfcheck('recheck', now=30000 + P)
ok(list(r['off']) == ['a'] and SWITCHED == [] and r['off']['a']['since'] == 20001 + P, 'and stays off while it lasts')
DOUBTED = set()
r = core.selfcheck('recheck', now=30100 + P)
ok(r['off'] == {} and r['doubts'] == {} and SWITCHED == [('a', False)], 'the first look that passes brings it back on')
DOUBTED = {'a1'}
core.selfcheck('recheck', now=40000)
DOUBTED = set()
core.selfcheck('recheck', now=41000)
DOUBTED = {'a1'}
r = core.selfcheck('recheck', now=40000 + P)
ok(r['off'] == {} and r['doubts'] == {'a1': 40000 + P}, 'one that passed in between begins anew')
r = core.selfcheck('recheck', now=30000)
ok(r['doubts'] == {'a1': 30000}, 'a record later than the clock: since now')
core.save(core.record_path(), {'doubts': {'a1': 'x'}, 'off': [], 'unlooked': 7})
r = core.selfcheck('recheck', now=30001)
ok(r['doubts'] == {'a1': 30001} and r['off'] == {}, 'a record not as written: the same')
afresh()
Fake.uses = {'a': False}
core.selfcheck('boot', now=50000)
core.main(['--after', 'recheck'], Fake)
ok(core.record()['unlooked'] == {} and 'a1' in printed[-1].get('doubts', {}), 'the hourly look goes on for one not in use too')
core.save(core.record_path(), dict(core.record(), doubts={'a1': 50000}))
r = core.selfcheck('recheck', now=50000 + P)
ok(r['off']['a']['in_use'] is False, 'which goes off as it, marked so')
afresh()
Fake.uses, DOUBTED, UNSEEN = {}, set(), {'a1'}
core.selfcheck('boot', now=60000)
r = core.selfcheck('recheck', now=60000 + 9 * core.LONG)
ok(r['off'] == {} and r['doubts'] == {}, 'want of memory alone never switches anything off, however long')
UNSEEN = set()
afresh()
Fake.answers = {'b1': 'broken'}
core.checks = then_unseen
r = core.selfcheck('boot', now=70000)
ok(r['off'] == {} and r['doubts'] == {'b1': 70000}, 'a failure its second look had no answer to is in doubt')
core.checks = lambda only=None: [] if only else original(only)
r = core.selfcheck('recheck', now=70000 + P - 1)
ok(r['off'] == {} and r['doubts'] == {'b1': 70000}, 'one its second look said nothing of too')
core.checks = then_unseen
r = core.selfcheck('recheck', now=70000 + P)
ok(list(r['off']) == ['b'], 'and has failed once each look for that long found it so')
afresh()
Fake.answers = {'b1': 'broken'}
core.checks = lambda only=None: [] if only else original(only)
r = core.selfcheck('boot', now=80000)
ok(r['off'] == {} and r['doubts'] == {'b1': 80000}, 'one its first second look said nothing of is in doubt from then')
core.checks = original
Fake.answers = {}

# a look that cannot be made at all, or was made in the middle of an update
afresh()
AWAY = []
core.away = lambda: AWAY.pop(0) if AWAY else ''
Fake.answers = {'a1': 'gone', 'b1': 'gone'}
AWAY[:] = ['no parser']
r = core.selfcheck('update', now=11000)
ok(r['off'] == {} and SWITCHED == [] and r['checks'] == [] and r['unlooked'] == {'': {'since': 11000, 'reason': 'no parser', 'told': False}}
   and core.record()['unlooked'] == r['unlooked'], 'OPNsense\'s configuration not to be read: no check counts, nothing is switched off')
ok([p for p, m in LOGGED] == [WARN] and 'everything stays as it is: no parser' in LOGGED[0][1], 'one warning says it')
AWAY[:] = ['', 'no parser']
r = core.selfcheck('recheck', now=11100)
ok(r['off'] == {} and SWITCHED == [] and r['unlooked']['']['since'] == 11000 and LOGGED[-1][0] == NOTE,
   'asked again after a failure: a parser gone in the middle of the look is no failure either')
AWAY[:] = []
r = core.selfcheck('recheck', now=11200)
ok(sorted(r['off']) == ['a', 'b'] and r['unlooked'] == {}, 'the next look that can be made judges')
Fake.answers = {}
AWAY[:] = ['', 'no parser']
SWITCHED.clear()
r = core.selfcheck('recheck', now=11300)
ok(sorted(r['off']) == ['a', 'b'] and r['off']['a']['since'] == 11200 and SWITCHED == [],
   'nor does a pass count then: a check that reads no configuration may find nothing wrong')
core.quiet = lambda after=None: False
r = core.selfcheck('recheck', now=11400)
ok(sorted(r['off']) == ['a', 'b'] and SWITCHED == [] and r['again'] is True and LOGGED[-1][0] == NOTE
   and 'began in the middle' in LOGGED[-1][1], 'an update that began in the middle of the look: nothing of it counts')
ok(list(core.record()['unlooked']) == [''], 'and the hourly look goes on')
core.quiet = lambda after=None: True
Fake.switch = staticmethod(refuses)
core.selfcheck('recheck', now=11500)
Fake.switch = switches
SWITCHED.clear()
AWAY[:] = ['no parser']
r = core.selfcheck('recheck', now=11600)
ok(r['due'] == {'a': 11500, 'b': 11500} and SWITCHED == [], 'a switch still due waits too: it reads the same configuration')
core.selfcheck('recheck', now=11700)
ok(SWITCHED == [('a', False), ('b', False)] and core.record()['due'] == {}, 'and is done by the next look')

# what counts all the same while OPNsense's configuration cannot be read: a rule OPNsense writes wrong, which the next
# filter load would give pf, and after PATIENCE seconds whatever fails
WRONG = {'conf': {'type': 'block', 'direction': 'in', 'from': '<t_x>', 'descr': 'X: x'}, 'text': 'block in from {any} to {any} # X: x\n'}
RIGHT = dict(WRONG, text='block in from {<t_x>} to {any} # X: x\n')
DRY = []


def dry_run():
    """The dry run's answer: the rules in DRY, the last for every look after."""
    return {'firewall': {'rules': [DRY.pop(0) if len(DRY) > 1 else DRY[0]], 'error': None, 'stopped': None}}


core._data['firewall'] = {'part': 'a', 'marker': 'X: '}
core.probe = dry_run
Fake.answers = {'b1': 'gone'}
Fake.switch = staticmethod(refuses)
DRY[:] = [RIGHT]
core.selfcheck('boot', now=11800)
Fake.switch = switches
for rules, words, now_off in (([RIGHT], 'written right', []), ([WRONG, RIGHT], 'written wrong once', []), ([WRONG], 'written wrong', ['a'])):
    core.save(core.record_path(), dict(core.record(), off={}, unlooked={}, doubts={}, due={'b': 11800}))
    SWITCHED.clear()
    LOGGED.clear()
    AWAY[:] = ['no parser'] * 9
    DRY[:] = rules
    r = core.selfcheck('update', now=11900)
    ok(list(r['off']) == now_off and SWITCHED == [(p, True) for p in now_off] and r['due'] == {'b': 11800} and
       r['unlooked']['']['reason'] == 'no parser' and r['doubts'][''] == 11900 and len(core.record()['off']) == len(now_off),
       'OPNsense\'s configuration not to be read, a rule %s: %s, and nothing else is judged or switched' % (
           words, 'its part goes off at once' if now_off else 'every part stays'))
AWAY[:] = ['no parser'] * 9
DRY[:] = [RIGHT]
r = core.selfcheck('recheck', now=11950)
ok(list(r['off']) == ['a'] and r['doubts'][''] == 11900, 'one off by it does not come back on while the rest cannot be looked at')
core.probe = lambda: {'firewall': {'rules': [], 'error': 'refused', 'stopped': None}}
core.save(core.record_path(), dict(core.record(), off={}, due={}))
AWAY[:] = ['no parser'] * 9
r = core.selfcheck('recheck', now=11900 + P - 1)
ok(r['off'] == {}, 'a hook that stopped is not such a rule: it may stop for what is away')
AWAY[:] = ['no parser'] * 9
SWITCHED.clear()
LOGGED.clear()
r = core.selfcheck('recheck', now=11900 + P)
ok(sorted(r['off']) == ['a', 'b'] and SWITCHED == [('a', True), ('b', True)] and r['doubts'] == {'': 11900} and '' not in r['unlooked'] and
   any(p == NOTE and m == 'no parser, for %d hours now: what fails counts all the same' % (P // 3600) for p, m in LOGGED),
   'at every look for %d hours: whatever fails counts, and the log says so' % (P // 3600))
AWAY[:] = []
core.probe = dry_run
Fake.answers = {}
r = core.selfcheck('recheck', now=11999 + P)
ok(r['off'] == {} and r['doubts'] == {}, 'read again, and passing: all as before')

# the early look, after the packages of an update and before the rest of it
core._data['opnsense'] = [{'section': 'classes', 'entry': 'A', 'part': 'a'}, {'section': 'classes', 'entry': 'B', 'part': 'b'},
                          {'section': 'files', 'entry': '/sbin/none', 'part': 'b'}, {'section': 'runtime', 'entry': '/usr/local/none', 'part': 'b'}]
CLASSES = {}
core.probe = lambda: {'classes': [{'entry': n, 'ok': CLASSES.get(n, True)} for n in 'AB'], 'firewall': {'rules': DRY[:1]}}
core.held = lambda path: False
core.pkg_running = lambda: False
ok([core.of_packages(dict({'section': s}, **{k: v})) for s, k, v in (
    ('classes', 'entry', 'A'), ('functions', 'entry', 'f'), ('configd', 'entry', 'x y'), ('templates', 'entry', 'O/F'),
    ('files', 'entry', '/usr/local/x'), ('texts', 'path', '/usr/local/x'), ('files', 'entry', '/sbin/x'), ('texts', 'path', '/etc/x'),
    ('runtime', 'entry', '/usr/local/x'), ('captiveportal', 'entry', 't.c'))] == [True] * 6 + [False] * 4,
   'of the contract it looks at what the packages alone decide')
DRY[:] = [RIGHT]
Fake.answers = {'a1': 'gone', 'c1': 'gone'}
afresh()
r = core.selfcheck('update', now=80000, packages=True)
ok(not os.path.exists(core.record_path()) and SWITCHED == [] and LOGGED == [] and '3 checks' in r['message'],
   'nothing of it failed: no record, no line, no switch - the plugin\'s own checks, a path of base\'s and one made at run time not asked')
core.save(core.record_path(), {'off': {'a': {'since': 1, 'checks': ['a1'], 'in_use': True}}, 'failing': {'c': {'since': 2, 'checks': ['c1']}},
                               'due': {'c': 3}, 'unlooked': {'c': {'since': 4, 'reason': 'x', 'told': False}}, 'doubts': {'c1': 5}})
CLASSES['B'] = False
r = core.selfcheck('update', now=80100, packages=True)
kept = core.record()
ok(sorted(kept['off']) == ['a', 'b'] and kept['off']['a']['since'] == 1 and SWITCHED == [('b', True)] and kept['due'] == {'c': 3} and
   kept['failing']['c']['since'] == 2 and kept['unlooked'] == {'c': {'since': 4, 'reason': 'x', 'told': False}} and kept['doubts'] == {'c1': 5},
   'a class the packages took away: its part goes off, now; none comes back on, and the rest is left to the whole look')
ok(any('after the packages of an update' in m and '3 checks, 1 failed' in m for p, m in LOGGED), 'the last line of it says which look it was: %s' % LOGGED[-1][1])
for name, value in (('pkg_running', True), ('held', True)):
    afresh()
    setattr(core, name, lambda *a, value=value: value)
    r = core.selfcheck('update', now=80200, packages=True)
    setattr(core, name, lambda *a: False)
    ok(not os.path.exists(core.record_path()) and SWITCHED == [], 'pkg, or the boot, begun in the middle of it (%s): it does not count' % name)
DRY[:] = [WRONG]
for asked, now_off in (([''] * 9, ['a', 'b']), (['no parser'] * 9, ['a'])):
    afresh()
    AWAY[:] = asked
    core.selfcheck('update', now=80300, packages=True)
    ok(sorted(core.record()['off']) == now_off, 'a rule the new classes write wrong goes off before the reboot%s' % (
        ', and it alone where the configuration cannot be read' if asked[0] else ''))
AWAY[:] = []
core._data['firewall'], core._data['opnsense'] = None, []
core.probe = lambda: {}
Fake.answers = {}

# no room for the record
full = OSError(errno.ENOSPC, 'No space left on device')
real_save = core.save


def no_room(path, value):
    raise full


Fake.answers = {'a1': 'gone'}
core.selfcheck('boot', now=11800)
core.save = no_room
Fake.answers = {}
LOGGED.clear()
SWITCHED.clear()
r = core.selfcheck('recheck', now=11900)
ok(SWITCHED == [('a', False)] and not os.path.exists(core.record_path()) and core.off('a') is None and
   any(p == WARN and 'could not be written' in m for p, m in LOGGED),
   'a part that passes again with no room for the record: the one before is taken away, and nothing stays off by it')
core.save = real_save
Fake.answers = {'a1': 'gone', 'b1': 'gone'}
core.selfcheck('boot', now=12000)
core.save = no_room
Fake.answers = {'b1': 'gone'}
SWITCHED.clear()
LOGGED.clear()
r = core.selfcheck('recheck', now=12100)
ok(core.off('b') is not None and core.off('a') is not None and SWITCHED == [], 'with a part still off it stays, and nothing is switched')
ok([m for p, m in LOGGED if p == ERR] == ['the record could not be written (%s): no part goes off or comes back on until it can be' % full] and
   (NOTE, 'part b still off: b1 failed: gone') in LOGGED and not any('part a switched on' in m for p, m in LOGGED) and list(r['due']) == ['a'],
   'the log says that it could not be written, and nothing of a part that is back on')
Fake.left = {'b'}
core.selfcheck('recheck', now=12110)
ok(SWITCHED == [('b', True)], 'the one still off, of which something is left, is switched off again: its code reads the record that has it off')
Fake.left = set()
Fake.answers = {'a1': 'gone', 'b1': 'gone', 'c1': 'gone', 'w1': 'warned'}
core.save = real_save
afresh()
core.selfcheck('boot', now=12120)
core.save = no_room
Fake.answers = {'a1': 'gone', 'c1': 'gone'}
SWITCHED.clear()
LOGGED.clear()
core.selfcheck('recheck', now=12130)
ok(SWITCHED == [] and core.off('b') is not None and [m for p, m in LOGGED if p == NOTE][:2] == [
    'part a still off: a1 failed: gone', 'part c, a check still failing: c1 failed: gone'], 'one that is back on waits for the record too')
core.save = real_save
r = core.selfcheck('recheck', now=12140)
ok(SWITCHED == [('b', False)] and list(r['off']) == ['a'] and r['due'] == {}, 'and is switched on by the first look that can write it')
# what fails while there is no room, and nothing was off before
for what, before in (('no record before', None), ('one that says that all is well', {}), ('one damaged', 'x')):
    afresh()
    Fake.answers = {}
    if before == {}:
        core.selfcheck('boot', now=12150)
    elif before:
        with open(core.record_path(), 'w') as h:
            h.write('{"off": {"b": {"sin')
    core.save = no_room
    Fake.answers = {'a1': 'gone', 'c1': 'gone', 'w1': 'warned', 'e1': 'erred'}
    LOGGED.clear()
    SWITCHED.clear()
    r = core.selfcheck('boot', now=12160)
    ok([m for p, m in LOGGED if p in (ERR, WARN)] == [
        'the record could not be written (%s): no part goes off or comes back on until it can be' % full,
        'part a to be switched off, not done yet: a1 failed: gone', 'part c, nothing switched off: c1 failed: gone',
        'w1 failed: warned', 'e1 failed: erred'] and SWITCHED == [] and core.off('a') is None and r['due'] == {'a': 12160},
       'no room for the record, %s: every failure is said all the same, and no switch is run that its part\'s code would not know of' % what)
    core.main(['--after', 'recheck'], Fake)
    ok('off' in printed[-1] and SWITCHED == [], 'the hourly look goes on')
    core.save = real_save
    core.main(['--after', 'recheck'], Fake)
    ok(SWITCHED == [('a', True)] and core.off('a') is not None and core.record()['due'] == {}, 'and switches it off once there is room')
ROOM = [False, True]
afresh()
core.save = lambda path, value: real_save(path, value) if ROOM.pop(0) else no_room(path, value)
SWITCHED.clear()
Fake.answers = {'a1': 'gone'}
core.selfcheck('boot', now=12170)
ok(SWITCHED == [] and core.off('a') is not None and core.record()['due'] == {'a': 12170}, 'room again a moment later: written then, its switch due')
core.save = real_save
core.selfcheck('recheck', now=12180)
ok(SWITCHED == [('a', True)] and core.record()['due'] == {}, 'and done by the next look')
Fake.uses = {'a': False}
afresh()
core.save = no_room
core.selfcheck('boot', now=12190)
ok((WARN, 'part a to be switched off, not done yet: a1 failed: gone') in LOGGED, 'one not in use: a warning, as with room')
Fake.uses = {}
core.save = real_save
afresh()
Fake.answers = {'c1': 'gone'}
core.selfcheck('boot', now=12191)
core.save = no_room
LOGGED.clear()
core.selfcheck('recheck', now=12192)
ok(core.record()['failing']['c']['since'] == 12191 and said_of_c() == [(NOTE, 'part c, a check still failing: c1 failed: gone')],
   'a record the hourly look goes on by stays, and one that only warns is not said anew')
core.save = real_save
afresh()
Fake.answers = {}
core.selfcheck('boot', now=12193)
core.save = no_room
AWAY[:] = ['no parser']
core.selfcheck('boot', now=12194)
ok(not os.path.exists(core.record_path()), 'nothing could be looked at and that cannot be kept: no record is left that says that all is well')
core.save = real_save
afresh()
core.save(core.record_path(), {'off': {'a': {'since': 1, 'checks': ['a1'], 'in_use': True}}, 'due': {}})
core.save = no_room
AWAY[:] = ['no parser']
core.selfcheck('boot', now=12195)
ok(core.off('a') is not None, 'one by which a part is off stays')
AWAY[:] = []
# a disk that only reads: the one before cannot be taken away either
core.save = no_room
real_unlink, os.unlink = os.unlink, lambda path, *a, **k: (_ for _ in ()).throw(OSError(errno.EROFS, 'reads only'))
LOGGED.clear()
SWITCHED.clear()
try:
    core.selfcheck('recheck', now=12196)
finally:
    os.unlink = real_unlink
ok(SWITCHED == [] and core.off('a') is not None and [m for p, m in LOGGED if p == ERR] == [
    'the record could not be written (%s): no part goes off or comes back on until it can be' % full] and
   not any('nothing is off' in m for p, m in LOGGED), 'a disk that only reads: the part stays off, and the log does not say that it is on')
core.save = real_save
Fake.answers = {'b1': 'gone', 'a1': 'gone'}
afresh()
core.selfcheck('boot', now=12197)
Fake.answers = {'b1': 'gone'}
ROOM = []


def room(path, value):
    """The record written as often as ROOM says, then not."""
    if not ROOM.pop(0):
        raise full
    real_save(path, value)


core.save = room
Fake.answers = {}
Fake.switch = staticmethod(refuses)
ROOM[:] = [True, True]
core.selfcheck('recheck', now=12200)
ok(ROOM == [True] and core.record()['due'] == {'a': 12200, 'b': 12200}, 'a switch not done: the record says so already, and is not written again')
Fake.switch = staticmethod(lambda part, now_off: SWITCHED.append((part, now_off)) if part == 'a' else refuses(part, now_off))
ROOM[:] = [True, False]
core.selfcheck('recheck', now=12300)
ok(ROOM == [] and core.record()['due'] == {'a': 12200, 'b': 12200}, 'one done with no room to write it: it stays due, and the next hour does it again')
Fake.switch = switches
ROOM[:] = [True, False]
core.selfcheck('recheck', now=12400)
ok(ROOM == [] and not os.path.exists(core.record_path()), 'all done with no room to write it: no record is left that says it is due')
core.save = real_save
Fake.answers = {'a1': 'gone'}
core.selfcheck('boot', now=12500)
Fake.answers = {}
for written_then, words in ((True, 0), (False, 1)):
    core.save = room
    Fake.switch = staticmethod(refuses)
    ROOM[:] = [False, written_then]
    LOGGED.clear()
    core.selfcheck('recheck', now=12600)
    ok(ROOM == [] and (core.record().get('due') == {'a': 12600}) is written_then and
       len([m for p, m in LOGGED if p == ERR and 'waits for the next boot or update' in m]) == words,
       'the record of before taken away and the switch not done: written once more, %s' % ('and the next hour does it' if written_then else 'or said'))
    core.save = real_save
    Fake.answers = {'a1': 'gone'}
    Fake.switch = switches
    core.selfcheck('boot', now=12700)
    Fake.answers = {}
Fake.answers = {}
with open(os.path.join(WORK, 'not-a-folder'), 'w'):
    pass
try:
    core.save(os.path.join(WORK, 'not-a-folder', 'x'), {})
    ok(False, 'save(): an error where there is no folder')
except OSError:
    ok(True, 'save(): an error where there is no folder')
ON_DISK = []
real_fsync, real_replace = os.fsync, os.replace
os.fsync = lambda fd: ON_DISK.append(('on disk', os.fstat(fd).st_size)) or real_fsync(fd)
os.replace = lambda old, new: ON_DISK.append(('renamed', os.path.getsize(old))) or real_replace(old, new)
try:
    core.save(os.path.join(WORK, 'whole.json'), {'off': {}})
finally:
    os.fsync, os.replace = real_fsync, real_replace
ok(ON_DISK == [('on disk', 12), ('renamed', 12)], 'save(): all of it on the disk before it takes its name: %s' % ON_DISK)
os.makedirs(os.path.join(WORK, 'taken', 'by'))
try:
    core.save(os.path.join(WORK, 'taken'), {})
    ok(False, 'save(): one that cannot take its place leaves nothing beside it')
except OSError:
    ok(not os.path.exists(os.path.join(WORK, 'taken.new')), 'save(): one that cannot take its place leaves nothing beside it')

# the waiting run: it waits, takes its turn, and starts the look anew
TURNS = []
QUIET = []
WAITED = []
core.quiet = lambda after=None: QUIET.pop(0) if QUIET else True
core.wait_quiet = lambda limit, after=None: WAITED.append(after) or bool(limit > 0)
core.anew = lambda after: TURNS.append(after) or (core.AGAIN if len(TURNS) == 1 and AWAY == ['again'] else 0)
QUIET[:] = [False]
core.main(['--after', 'boot', '--wait'], Fake)
ok(TURNS == ['boot'] and WAITED == ['boot', 'boot'], 'an update that began while it queued for its turn is waited for, then it looks')
TURNS.clear()
WAITED.clear()
AWAY[:] = ['again']
core.main(['--after', 'install', '--wait'], Fake)
ok(TURNS == ['install'] * 2 and len(WAITED) == 2, 'one that came in the middle of the look too: it waits and looks again')
AWAY[:] = []
TURNS.clear()
core.POLL = 0.01
for left, what in (([False, False, True], 'before it queues'), ([True, False, False, True], 'as its turn comes')):
    TURNS.clear()
    QUIET[:] = left
    core.main(['--after', 'recheck'], Fake)
    ok(TURNS == ['recheck'] and WAITED == ['install'] * 2, 'the hourly look gives a pkg that is over in a moment that moment, %s' % what)
for left, what in (([], 'before it queues'), ([True], 'as its turn comes')):
    TURNS.clear()
    QUIET[:] = left + [False] * 99999
    core.LULL = core.SETTLE = 0.05
    core.main(['--after', 'recheck'], Fake)
    ok(TURNS == [] and 'the next hour looks' in printed[-1]['message'], 'one that goes on, %s: the next hour looks' % what)
QUIET[:] = []
TURNS.clear()
with open(core.SHARED_LOCK, 'a') as mine:
    fcntl.flock(mine, fcntl.LOCK_EX)
    core.SHARED_WAIT = 0
    core.main(['--after', 'boot', '--wait'], Fake)
    ok(TURNS == ['boot'], 'another plugin\'s look that goes on past SHARED_WAIT is not waited for any longer')
# no room for the lock's file, after a boot, which empties /var/run: a folder of its name stands in for that
FOLDER = os.path.join(WORK, 'no-room')
os.makedirs(os.path.join(FOLDER, 'shared.lock'))
shared, core.SHARED_LOCK = core.SHARED_LOCK, os.path.join(FOLDER, 'shared.lock')
kept_anew, HELD = core.anew, []


def folder_held(after):
    other = os.open(FOLDER, os.O_RDONLY)
    try:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        HELD.append(False)
    except OSError:
        HELD.append(True)
    os.close(other)
    return kept_anew(after)


TURNS.clear()
core.anew = folder_held
core.main(['--after', 'boot', '--wait'], Fake)
ok(TURNS == ['boot'] and HELD == [True], 'the file of the lock they share cannot be made: it looks, its folder locked meanwhile')
folder_held('after')
ok(HELD == [True, False], 'and no longer once it has looked')
core.anew, core.SHARED_LOCK = kept_anew, shared
# after an update: an early look where the firmware run goes on after its packages, then the whole one
core.pkg_running = lambda: False
core.held = lambda path: False
core.anew = lambda after, packages=False: TURNS.append((after, packages)) or 0
for goes_on, busy, wanted in ((True, [False], [('update', True), ('update', False)]), (True, [True], [('update', False)]),
                              (False, [], [('update', False)])):
    core.packages_in = lambda limit, goes_on=goes_on: goes_on
    TURNS.clear()
    QUIET[:] = busy
    core.main(['--after', 'update', '--wait'], Fake)
    ok(TURNS == wanted, 'after an update%s: %s' % (
        ', the firmware run going on after its packages' if busy == [False] else ', all of it ended while it queued' if goes_on else ' of packages alone',
        'the early look, then the whole one' if len(wanted) == 2 else 'the whole look alone'))
core.packages_in = lambda limit: 1 / 0
TURNS.clear()
QUIET[:] = []
for after in ('boot', 'install'):
    core.main(['--after', after, '--wait'], Fake)
core.main(['--after', 'update'], Fake)
ok(TURNS == [('boot', False), ('install', False), ('update', False)], 'no early look after a boot or an install, nor by a run that does not wait')
TAKEN = []
real_take, core.take = core.take, lambda lock, wait: TAKEN.append(lock.name) or True
OWN = os.path.join(WORK, 'selfcheck.lock')
for argv, wanted in ((['--after', 'boot', '--wait'], [core.SHARED_LOCK, OWN]), ([], [OWN])):
    TAKEN.clear()
    core.main(argv, Fake)
    ok(TAKEN == wanted, 'the lock all plugins share is taken first, the plugin\'s own then' if argv else 'a run by hand does not queue behind the other plugins\'')
core.take = real_take
core.WAIT_LIMIT = -1
core.SCRIPT = core.__file__
TURNS.clear()
afresh()
core.main(['--after', 'boot', '--wait'], Fake)
ok(TURNS == [] and 'still going on' in core.record()['unlooked']['']['reason'], 'one that waited past WAIT_LIMIT leaves it to the hourly look')
core.SCRIPT = os.path.join(WORK, 'removed.py')
afresh()
core.main(['--after', 'boot', '--wait'], Fake)
ok(not os.path.exists(core.record_path()), 'and writes nothing where the plugin was removed meanwhile')
# removed while it queued: its folder is gone with it, and is not made again
core._data = dict(core._data, state_dir=os.path.join(WORK, 'gone-db'), record=os.path.join(WORK, 'gone-db', 'selfcheck.json'))
core.WAIT_LIMIT, core.log = 60, lambda priority, message: LOGGED.append((priority, message))
core.SCRIPT = core.__file__


def goes_while_it_queues(lock, wait):
    core.SCRIPT = os.path.join(WORK, 'removed.py')
    if whole:
        shutil.rmtree(core.state_dir())
    return True


for whole in (True, False):
    core.SCRIPT, core.take = core.__file__, goes_while_it_queues
    TURNS.clear()
    LOGGED.clear()
    core.main(['--after', 'boot', '--wait'], Fake)
    ok(TURNS == [] and LOGGED == [] and not os.path.exists(os.path.join(core.state_dir(), 'selfcheck.lock')) and
       os.path.exists(core.state_dir()) is not whole,
       'nor says anything, or makes its folder or its lock again, where that was while it queued: %s' % LOGGED)
core.take = real_take
os.rmdir(core.state_dir())
core.main(['--after', 'recheck'], Fake)
ok(LOGGED == [] and not os.path.exists(core.state_dir()), 'nor does the hourly look that began before the removal')
core.wait_quiet = lambda limit, after=None: 1 / 0
core.SCRIPT = core.__file__
core.main(['--after', 'boot', '--wait'], Fake)
ok([m for p, m in LOGGED] == ['stopped: division by zero'], 'what stops a look is said where the plugin is there')


def goes_as_it_stops(limit, after=None):
    core.SCRIPT = os.path.join(WORK, 'removed.py')
    raise ImportError('one of its files')


core.wait_quiet = goes_as_it_stops
LOGGED.clear()
core.main(['--after', 'boot', '--wait'], Fake)
ok(LOGGED == [], 'and is not where the plugin goes with it')
# a package from before the self-check, removed: a later release over it had brought the self-check, which pkg leaves
core.wait_quiet, core.SCRIPT = lambda limit, after=None: True, core.__file__
FILES = core.OF_OLD
for left in (FILES[:1], FILES[1:], ()):
    core.OF_OLD = tuple(path if path in left else path + '.gone' for path in FILES)
    for argv in (['--after', 'recheck'], ['--after', 'boot', '--wait'], []):
        core.save(core.record_path(), {'off': {'a': {'since': 1, 'checks': ['a1'], 'in_use': True}}})
        for seen in (TURNS, LOGGED, printed):
            seen.clear()
        core.main(argv, Fake)
        got, run = (len(TURNS), core.off('a') is not None, LOGGED, printed), ' '.join(argv) or 'by hand'
        if left:
            ok(got == (1, True, [], []), '%s, the plugin\'s %s there: it looks' % (run, os.path.basename(left[0])))
        else:
            ok(got == (0, False, [], [{'message': 'the plugin is not there any more'}]),
               '%s, nothing of the plugin there but this: nothing is looked at or said, and its record goes, by which '
               'OPNsense\'s status names a part: %s' % (run, got))
core.OF_OLD = FILES
del core.print
importlib.reload(core)
fake_core()
Fake.answers = {'a1': 'gone'}
afresh()
real_checks = core.checks


def goes_in_the_middle(only=None):
    core.SCRIPT = os.path.join(WORK, 'removed.py')
    return real_checks(only)


core.checks = goes_in_the_middle
r = core.selfcheck('recheck', now=77000)
ok('removed' in r['message'] and not os.path.exists(core.record_path()) and SWITCHED == LOGGED == [],
   'the plugin removed in the middle of the look: what is gone with it is no failure, nothing is written, switched or said')
Fake.answers = {}
importlib.reload(core)

# the look in a process of its own, and what it is asked: the script itself, in a folder of a plugin's
ANEW = os.path.join(WORK, 'anew')
os.makedirs(ANEW)
for name in ('selfcheck_core.py', 'self-update.py'):
    shutil.copy(os.path.join(SCRIPTS, name), ANEW)
with open(os.path.join(ANEW, 'selfcheck_data.json'), 'w') as h:
    json.dump({'plugin': 'os-fake', 'tag': 'fake', 'state_dir': os.path.join(ANEW, 'db'), 'parts': {'a': 'part a'}, 'services': False}, h)
with open(os.path.join(ANEW, 'selfcheck.py'), 'w') as h:
    h.write('import os\nimport sys\nimport selfcheck_core as core\ncore.LOGGER = "/nonexistent"\n'
            '@core.check("whose", "a")\ndef whose():\n    with open(%r, "a") as h:\n        h.write("%%d %%s\\n" %% (os.getpid(), " ".join(sys.argv[1:])))\n'
            '    return ""\nif __name__ == "__main__":\n    print(os.getpid())\n    sys.exit(core.main(sys.argv[1:], sys.modules[__name__]))\n'
            % os.path.join(ANEW, 'who.txt'))
out = subprocess.run([sys.executable, os.path.join(ANEW, 'selfcheck.py')], capture_output=True, text=True, timeout=120)
who = read(os.path.join(ANEW, 'who.txt')).split()
ok(out.returncode == 0 and who[1:] == ['--after', 'manual', '--look'] and out.stdout.split()[0] != who[0] == out.stdout.split()[1],
   'the run waits and takes the locks; a process started anew looks: %s' % (' '.join(who) + ' ' + ' '.join(out.stderr.split())[-300:]))
ok(json.loads(out.stdout.splitlines()[-1])['off'] == {} and json.loads(read(os.path.join(ANEW, 'db', 'selfcheck.json')))['kit'] == core.KIT,
   'its answer is what the run prints, and it writes the record')
core._data = {'plugin': 'os-fake', 'state_dir': os.path.join(WORK, 'anew-db'), 'parts': {'a': 'part a'}}
core.log = lambda priority, message: LOGGED.append((priority, message))
core.SCRIPT = os.path.join(WORK, 'ends.py')
for code, words in (('import os; os.kill(os.getpid(), 9)', 'ended by signal 9'), ('import sys; sys.exit(1)', 'ended with status 1')):
    with open(core.SCRIPT, 'w') as h:
        h.write(code + '\n')
    core.anew('boot')
    ok(words in core.record()['unlooked']['']['reason'], 'a look %s: nothing is judged, the hourly look goes on' % words)
with open(core.SCRIPT, 'w') as h:
    h.write('import os, sys\nos.unlink(__file__)\nsys.exit(1)\n')
os.remove(core.record_path())
core.anew('boot')
ok(not os.path.exists(core.record_path()), 'one that ended as its plugin was removed: no record is written again')
core.save(core.record_path(), {})
with open(core.SCRIPT, 'w') as h:
    h.write('import os, sys\nopen(%r, "w").write(" ".join(sys.argv[1:]))\nos.kill(os.getpid(), 9)\n' % os.path.join(WORK, 'early.txt'))
os.remove(core.record_path())
core.anew('update', packages=True)
ok(read(os.path.join(WORK, 'early.txt')) == '--after update --look --packages' and not os.path.exists(core.record_path()),
   'the early look too is made by a process of its own; one that ended in the middle leaves it to the whole look')
core.SCRIPT = os.path.join(WORK, 'none.py')
ok(core.anew('boot') is None, 'a script that is not there any more: nothing is started')
core.print = lambda *a, **k: None
real_look, core.selfcheck = core.selfcheck, lambda after, packages=False: {'again': after == 'update'} if not packages else {}
ok((core.looked('update'), core.looked('boot')) == (core.AGAIN, 0),
   'the process that looks ends with a status of its own where an update came in the middle, for the waiting one to look again')
ok(core.main(['--after', 'update', '--look', '--packages'], Fake) == 0, '--packages is the early look')
core.selfcheck = real_look
del core.print

# whether OPNsense's configuration can be read, asked of a Python of its own
core.CONFIG = os.path.join(WORK, 'config.xml')
ok(core.away() == '', 'no configuration here: the parser alone is asked, and there')
for text, right in (('<opnsense><system/></opnsense>', True), ('', False), ('<opnsense><sys', False)):
    with open(core.CONFIG, 'w') as h:
        h.write(text)
    said = core.away()
    ok((said == '') is right and (right or 'cannot be read' in said), 'a configuration %s: %s' % ('whole' if right else 'emptied or cut short', said or 'read'))
    try:
        got = core.config().tag
    except core.Unlooked as e:
        got = str(e)
    ok(got == 'opnsense' if right else 'cannot be read' in got, 'config(), for a plugin\'s own check, too: %s' % got)
try:
    core.config(os.path.join(WORK, 'none.xml'))
    ok(False, 'config() of a file that is not there')
except core.Unlooked as e:
    ok('No such file' in str(e), 'config() of a file that is not there: no answer (%s)' % e)
# as OPNsense's Config::save() writes it: the lock taken, the file emptied, and written a while later
SAVE = ('import fcntl, sys, time\n'
        'handle = open(sys.argv[1], "r+")\n'
        'fcntl.flock(handle, fcntl.LOCK_EX)\n'
        'handle.truncate(0) if sys.argv[2] == "save" else None\n'
        'print("held", flush=True)\n'
        'time.sleep(float(sys.argv[3]))\n'
        'handle.write("<opnsense><saved/></opnsense>")\n')
for what, seconds, wait in (('save', 0.5, 10), ('hold', 5, 0.3)):
    with open(core.CONFIG, 'w') as h:
        h.write('<opnsense><before/></opnsense>')
    other = subprocess.Popen([sys.executable, '-c', SAVE, core.CONFIG, what, str(seconds)], stdout=subprocess.PIPE, text=True)
    other.stdout.readline()
    core.CONFIG_WAIT, began = wait, time.monotonic()
    got = [child.tag for child in core.config()]
    took = time.monotonic() - began
    other.kill() if what == 'hold' else None
    other.wait()
    ok(got == (['saved'] if what == 'save' else ['before']) and took < 4,
       'config() while the configuration is saved waits for it, and one only locked is read after the wait (%s, %s)' % (what, got))
core.PYTHON = os.path.join(WORK, 'python')
with open(core.PYTHON, 'w') as h:
    h.write('#!/bin/sh\necho "ImportError: No module named expat; use SimpleXMLTreeBuilder instead" >&2\nexit 1\n')
os.chmod(core.PYTHON, 0o755)
ok('No module named expat' in core.away(), 'a Python without its parser: %s' % core.away())
importlib.reload(core)

# what is waited for
for name in ('FIRMWARE_LOCK', 'BOOT_LOCK'):
    setattr(core, name, os.path.join(WORK, name))
RUNS = []
PGREPS = []


def pgrep(argv, timeout=60, **_kwargs):
    """What pgrep finds among the command lines in RUNS: with -x by the program's name, with -f by the whole line."""
    PGREPS.append(argv)
    found = [line for line in RUNS if (os.path.basename(line.split()[0]) in argv if '-x' in argv else re.search(argv[-1], line))]
    return subprocess.CompletedProcess(argv, 0 if found else 1, '', '')


core.run = pgrep
ok(core.quiet('update') and core.quiet('boot'), 'nothing going on')
for name in ('FIRMWARE_LOCK', 'BOOT_LOCK'):
    with open(getattr(core, name), 'w') as h:
        fcntl.flock(h, fcntl.LOCK_EX)
        ok(not core.quiet('update') and not core.quiet('boot'), '%s held is waited for, after an update too: base and kernel are replaced under it' % name)
        fcntl.flock(h, fcntl.LOCK_SH)
        ok(core.quiet('update'), 'another look that asks the same of %s at that moment is not' % name)
for line in ('/usr/sbin/pkg upgrade -y', '/bin/sh /usr/local/sbin/opnsense-update -bk'):
    RUNS = [line]
    ok(not core.quiet('update'), '%s is waited for' % line)
RUNS = [' '.join(argv) for argv in PGREPS]
ok(core.quiet('update'), 'nor is the pgrep of another plugin\'s look, whose command line has what it looks for: %s' % RUNS[-1])
# the end of an update's packages, the rest of it still to come
core.SETTLE = core.POLL = 0.01
UP = ['/usr/local/bin/python3 /usr/local/opnsense/service/configd.py console']
RUNS = UP
ok(not core.packages_in(5), 'packages_in(): an update of packages alone has ended: no early look')
with open(core.FIRMWARE_LOCK, 'w') as h, open(core.BOOT_LOCK, 'w') as b:
    fcntl.flock(h, fcntl.LOCK_EX)
    ok(core.packages_in(5), 'packages_in(): a firmware run that goes on after them leaves time for one')
    RUNS = UP + ['/usr/sbin/pkg upgrade -y']
    ok(not core.packages_in(0.1), 'packages_in(): not while pkg runs')
    RUNS = UP
    fcntl.flock(b, fcntl.LOCK_EX)
    ok(not core.packages_in(5), 'packages_in(): nor once the next boot goes on')
RUNS = UP + ['/bin/sh /usr/local/sbin/opnsense-update -bk']
ok(core.packages_in(5), 'packages_in(): one started by hand, which holds no lock, too')
RUNS = ['/bin/sh /usr/local/sbin/opnsense-update -P']
ok(not core.packages_in(0.1), 'packages_in(): not where configd does not run, as at the start of a boot, where a major upgrade puts them in')


class Passing:
    """The time module, sleep() adding to monotonic(), and a pkg that ends at `ends`."""
    now = 0
    ends = 17

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


core.time, core.SETTLE, core.POLL = Passing(), 10, 5
core.pkg_running = lambda: core.time.now < Passing.ends
core.configd_running, core.quiet, core.held = lambda: True, lambda after=None: False, lambda path: False
ok(core.packages_in(100) and core.time.now >= Passing.ends + core.SETTLE,
   'packages_in(): SETTLE seconds after the last pkg was seen, not after the first look (%d s)' % core.time.now)
importlib.reload(core)
fake_core()

Fake.answers = {'w1': 'warned', 'e1': 'erred'}
LOGGED.clear()
r = core.selfcheck('boot', now=7000)
ok(r['off'] == {} and any(p == WARN and 'w1 failed' in m for p, m in LOGGED) and any(p == ERR and 'e1 failed' in m for p, m in LOGGED),
   'a check of no part warns, one marked error is an error line; neither switches anything off')

core.check('boom', 'a')(lambda: 1 / 0)
Fake.answers = {}
r = core.selfcheck('boot', now=8000)
ok('a' in r['off'] and 'ZeroDivisionError' in [x for x in r['checks'] if x['id'] == 'boom'][0]['reason'],
   'a check that stops is failed, the error its reason')
core.CHECKS[:] = [c for c in core.CHECKS if c[0] != 'boom']

printed = []
real_print = print
core.print = lambda *a, **k: printed.append(a[0])
core.selfcheck = lambda after, now=None: 1 / 0
core.main(['--after', 'boot'], Fake)
ok(printed and 'stopped' in printed[-1], 'main() never fails its caller: it prints why it stopped')
del core.print
importlib.reload(core)
fake_core()
printed.clear()
core.print = lambda *a, **k: printed.append(a[0])
core.selfcheck('boot', now=8100)
core.main(['--after', 'recheck'], Fake)
ok(printed and 'nothing switched off' in printed[-1], 'the hourly look with nothing off reads its record and ends')
for text, what in ((None, 'no record'), ('', 'an empty one'), ('{"off": {"a": {"since": 80', 'one cut short'), ('[]', 'one of another shape')):
    os.remove(core.record_path())
    if text is not None:
        with open(core.record_path(), 'w') as h:
            h.write(text)
    core.main(['--after', 'recheck'], Fake)
    ok('checks' in printed[-1] and core.record().get('off') == {}, '%s says nothing: the hourly look looks, and writes one' % what)
    core.main(['--after', 'recheck'], Fake)
    ok('nothing switched off' in printed[-1], 'and the next one ends by it')
del core.print

importlib.reload(core)
real_stderr, sys.stderr = sys.stderr, io.StringIO()
try:
    rc = core.main(['--help'])
    helped = sys.stderr.getvalue()
finally:
    sys.stderr = real_stderr
ok(rc == 0 and '--after recheck' in helped and 'WHAT.' not in helped
   and helped.rstrip().endswith('selfcheck.py, from %s (https://github.com/AbdelmonemAwad/%s)' % (DATA['plugin'], DATA['plugin'])),
   'its help gives the ways to run it and says where it comes from: this plugin')


# ------------------------------------------------------------------- the services, through a restart
class Box:
    """pfctl and pgrep as a firewall answers them, configd and cron each gone for a number of looks."""

    def __init__(self, configd=0, cron=0, pf=True):
        self.gone = {'configd': configd, 'cron': cron}
        self.pf = pf
        self.looks = 0

    def run(self, argv, timeout=60, **kwargs):
        name = 'configd' if argv[-1] == 'configd.py' else argv[-1]
        if argv[0] == core.PFCTL:
            return subprocess.CompletedProcess(argv, 0, 'Status: %s\n' % ('Enabled' if self.pf else 'Disabled'), '')
        if '-a' not in argv:        # FreeBSD's pgrep leaves out its own ancestors: configd of a run by configctl, cron
            return subprocess.CompletedProcess(argv, 1, '', '')
        if name == 'configd':
            self.looks += 1
        if self.gone.get(name, 0) > 0:
            self.gone[name] -= 1
            return subprocess.CompletedProcess(argv, 1, '', '')
        return subprocess.CompletedProcess(argv, 0, '1\n', '')


class Clock:
    """The time services() reads, in place of the time module: monotonic() moves on only by sleep(), and
    each sleep is kept. A wait that goes on past 1000 readings or sleeps stops here, so it fails, not hangs."""

    def __init__(self):
        self.now = 0
        self.slept = []
        self.read = 0

    def monotonic(self):
        self.read += 1
        if self.read > 1000:
            raise RuntimeError('still waiting after 1000 readings of the clock')
        return self.now

    def sleep(self, seconds):
        if len(self.slept) >= 1000:
            raise RuntimeError('still waiting after 1000 sleeps')
        self.slept.append(seconds)
        self.now += seconds


def services(run):
    """services() with run() and a Clock in place: its reason, and the clock."""
    clock = Clock()
    core.run, core.time = run, clock
    return core.services(), clock


real_run, real_time = core.run, core.time
WAITS = -(-core.SERVICE_WAIT // core.POLL)          # the looks after the first, POLL seconds apart
try:
    box = Box()
    reason, clock = services(box.run)
    ok(reason == '' and box.looks == 1 and clock.slept == [], 'the services all there: one look, no wait, no reason')
    box = Box(configd=2, cron=1)
    reason, clock = services(box.run)
    ok(reason == '' and box.looks == 3 and clock.slept == [core.POLL] * 2,
       'configd gone for two looks and cron for one, as in a restart: looked for again POLL seconds apart, '
       'no reason (%d looks)' % box.looks)
    box = Box(pf=False)
    reason, clock = services(box.run)
    ok(reason == 'pf is not enabled' and box.looks == 1 and clock.slept == [],
       'pf off: said at once, nothing looked for again')
    box = Box(configd=99, cron=99)
    reason, clock = services(box.run)
    ok(reason == 'configd is not running; cron is not running' and box.looks == 1 + WAITS
       and clock.slept == [core.POLL] * WAITS,
       'gone past SERVICE_WAIT: both said, after %d looks POLL seconds apart' % box.looks)

    def no_pgrep(argv, timeout=60, **kwargs):
        if argv[0] == core.PGREP:
            raise OSError('no pgrep')
        return Box().run(argv)
    reason, clock = services(no_pgrep)
    ok(reason == 'pgrep could not be run; cron is not running', 'no pgrep: said')

    asked = []

    def stopped_with_a_job(argv, timeout=60, **kwargs):
        """cron stopped while a job it started still runs: a process of cron's name is there, so pgrep -x cron
        answers 0, and the daemon its pid file names is not, the file no longer locked, so pgrep -L -F answers 3
        (as FreeBSD 15.1 answered on 2026-12-22)."""
        if argv[0] == core.PGREP and argv[-1] == 'cron':
            asked.append(list(argv))
            return subprocess.CompletedProcess(argv, 3 if '-F' in argv else 0, '', '')
        return Box().run(argv)
    reason, clock = services(stopped_with_a_job)
    ok(reason == 'cron is not running' and clock.slept == [core.POLL] * WAITS,
       'cron stopped with a job of its still running: the job not taken for the daemon, said after SERVICE_WAIT (#1408)')
    ok(asked and all(x[:2] == [core.PGREP, '-a'] and '-L' in x and x[x.index('-F') + 1] == core.CRON_PID
                     for x in asked if '-F' in x) and all('-F' in x for x in asked),
       'cron looked for by its pid file, locked, and with -a, as the hourly look runs under it')
finally:
    core.run, core.time = real_run, real_time
    importlib.reload(core)


# --------------------------------------------------------------------------- what a switch() asks for
class Ends:
    """A program whose runs end as told, the last way for every run after: (status, stdout, stderr, seconds), or an
    exception and the seconds before it."""

    def __init__(self, *ways):
        self.ways = list(ways)
        self.asked = []
        self.clock = Clock()

    def run(self, argv, timeout=60, **kwargs):
        way = self.ways.pop(0) if len(self.ways) > 1 else self.ways[0]
        self.asked.append(list(argv))
        self.clock.now += way[-1]
        if isinstance(way[0], Exception):
            raise way[0]
        return subprocess.CompletedProcess(argv, *way[:3])


def asks(function, *ways):
    """What a function of the core's says where its programs end so: '' done, else its error; and the program."""
    ends = Ends(*ways)
    core.run, core.time = ends.run, ends.clock
    try:
        function()
        return '', ends
    except RuntimeError as e:
        return str(e), ends


wrote = []


def reload_filter(*words):
    """A filter reload, or the action given, while OPNsense writes the rules, and pf's refusal, at the times in wrote."""
    asked = core.run

    def run(argv, *more, **kw):
        for name, at in zip((core.RULES, core.RULES_ERROR), wrote):
            if at:
                with open(name, 'w') as h:
                    h.write('There were error(s) loading the rules: 192.0.2.1\n')
                os.utime(name, (at, at))
        return asked(argv, *more, **kw)
    core.run = run
    try:
        core.configctl(*(words or ('filter', 'reload', 'skip_alias')))
    finally:
        core.run = asked


RELOAD = [core.CONFIGCTL, '-w', str(core.CONFIGD_WAIT), 'filter', 'reload', 'skip_alias']
GONE = (255, '', 'configd socket missing (@/var/run/configd.socket)\n', core.CONFIGD_WAIT)
try:
    said, ends = asks(reload_filter, (0, 'OK\n', '', 2))
    ok(said == '' and ends.asked == [RELOAD] and ends.clock.slept == [], 'configd says OK: done, asked once')
    said, ends = asks(reload_filter, GONE, (0, 'OK\n', '', 2))
    ok(said == '' and len(ends.asked) == 2 and ends.clock.slept == [core.TRY_AGAIN],
       'no socket of configd\'s, as in a restart: asked again, and done')
    said, ends = asks(reload_filter, GONE)
    ok('configd socket missing' in said and len(ends.asked) == core.TRIES, 'configd gone for good: an error after %d' % core.TRIES)
    said, ends = asks(reload_filter, (0, 'Error (1)\n', '', 2))
    ok(said.endswith('filter reload skip_alias: Error (1)') and len(ends.asked) == core.TRIES,
       'configctl exits with 0 and says Error (1): not done')
    said, ends = asks(reload_filter, (0, 'Action not allowed or missing\n', '', 0))
    ok(said.endswith(': Action not allowed or missing'), 'an action configd has not: not done')
    said, ends = asks(reload_filter, (0, '', '', 3))
    ok(said.endswith(': no answer') and len(ends.asked) == core.TRIES, 'configd ended before it answered: not done')
    said, ends = asks(reload_filter, (0, '', 'error in configd communication, see syslog for details\n', 120))
    ok(said == '' and len(ends.asked) == 1, 'no answer within configctl\'s own 120 seconds: configd goes on with it, asked once')
    said, ends = asks(reload_filter, (0, '', '', core.CONFIGD_LIMIT + 2), (0, 'OK\n', '', 2))
    ok(said == '' and len(ends.asked) == 2, 'configd ended before it answered, long after its socket was waited for: not taken for its limit')
    core.RULES, core.RULES_ERROR = os.path.join(WORK, 'rules.debug'), os.path.join(WORK, 'rules.error')
    wrote[:] = (1000, 1001)
    said, ends = asks(reload_filter, (0, 'OK\n', '', 2))
    ok('pf refused the rules' in said and '192.0.2.1' not in said and len(ends.asked) == 1,
       'configd says OK and pf refused the rules: not done, not asked again at once, the owner\'s rule not said')
    wrote[:] = (1002, 1003)
    said, ends = asks(lambda: reload_filter('syslog', 'restart'), (0, 'OK\n', '', 2))
    ok(said == '' and core.rules_refused(), 'another action says nothing of the rules, refused while it ran')
    wrote[:] = ()
    said, ends = asks(reload_filter, (0, 'OK\n', '', 2))
    ok(said == '' and core.rules_refused(), 'a reload that wrote no rules, the filter disabled, and an older refusal: done')
    wrote[:] = (1004, None)
    said, ends = asks(reload_filter, (0, 'OK\n', '', 2))
    ok(said == '', 'an older refusal, the rules written again since: done')
    os.remove(core.RULES_ERROR)
    wrote[:] = (1005, None)
    said, ends = asks(reload_filter, (0, 'OK\n', '', 2))
    ok(said == '', 'no refusal: done')
    wrote[:] = ()
    said, ends = asks(lambda: core.step(['/x', 'run']), (1, '', '', 1), (0, '', '', 1))
    ok(said == '' and ends.asked == [['/x', 'run']] * 2 and ends.clock.slept == [core.TRY_AGAIN], 'a program that failed is run again')
    said, ends = asks(lambda: core.step(['/x', 'run']), (3, '', 'no\n httpd\n', 1))
    ok(said == '/x run: ended with status 3: no httpd', 'one that goes on failing: an error with its status and its words')
    said, ends = asks(lambda: core.step(['/x', 'run'], timeout=9), (subprocess.TimeoutExpired('/x', 9), 9))
    ok(said == '/x run: not ended within 9 seconds' and len(ends.asked) == 1, 'one that takes too long is not run again here')
    said, ends = asks(lambda: core.step(['/x', 'run']), (OSError('not there'), 0))
    ok(said == '/x run: not there' and len(ends.asked) == core.TRIES, 'one that cannot be started: an error')
    said, ends = asks(lambda: core.step(['/x', 'run'], undone=lambda ran: ran.stdout), (0, 'one failed', '', 1), (0, '', '', 1))
    ok(said == '' and len(ends.asked) == 2, 'one that says in its answer what failed is judged by it')
    says = {}
    for name, answer in (('done', '{"status": "ok", "errors": []}'), ('off', '{"status": "off"}'), ('plain', '{"changed": true}'),
                         ('failed', '{"status": "failed", "message": "no table"}'), ('steps', '{"status": "failed", "steps": ["a"]}'),
                         ('errors', '{"status": "ok", "errors": ["one", "two"]}'), ('nothing', ''), ('a list', '[]'),
                         ('busy', '{"status": "busy"}'), ('busy too', '{"message": "the last run\'s", "busy": true}'),
                         ('not busy', '{"status": "ok", "busy": false}'),
                         ('warned', '\nWarning: Undefined variable in /x on line 3\n{"status": "failed", "message": "no"}\n')):
        says[name] = asks(lambda: core.step(['/x'], undone=core.answered), (0, answer, '', 1))[0]
    ok(not (says['done'] or says['off'] or says['plain']), 'answered(): an answer that names no failure is done')
    ok(says['failed'] == '/x: no table' and says['errors'] == '/x: one; two' and '"steps": ["a"]' in says['steps'],
       'answered(): its message, its errors or the answer itself where it failed')
    ok(says['nothing'] == says['a list'] == '/x: no answer that can be read', 'answered(): no JSON object, not done')
    ok(says['busy'] == says['busy too'] == '/x: another run of it was under way' and not says['not busy'],
       'answered(): another run under way, which may have read the record before it changed: not done')
    ok(says['warned'] == '/x: no', 'answered(): read from the last line, a warning of PHP\'s before it')
    said, ends = asks(lambda: core.step(['/x'], undone=core.answered), (1, '{"status": "ok"}', 'stopped', 1))
    ok(said == '/x: ended with status 1: stopped {"status": "ok"}', 'answered(): an answer that names no failure and a status that does: not done')
    ran = []
    said, ends = asks(lambda: core.steps(reload_filter, lambda: ran.append('second'), lambda: 1 / 0), (0, 'Error (1)', '', 1))
    ok(ran == ['second'] and 'Error (1); ' in said and 'zero' in said, 'steps(): each run whatever became of the one before, every error said')
finally:
    core.run, core.time = real_run, real_time
    importlib.reload(core)
ok(core.run([sys.executable, '-c', r'import os; os.write(1, b"caf\xe9")']).stdout == 'caf\ufffd',
   'a program that prints a byte that is no UTF-8 is read all the same')

# ------------------------------------------------------------------- the contract on a made-up firewall
importlib.reload(core)
FW = os.path.join(WORK, 'fw')
os.makedirs(os.path.join(FW, 'actions.d'))
os.makedirs(os.path.join(FW, 'templates', 'OPNsense', 'IPFW'))
os.makedirs(os.path.join(FW, 'inc'))
open(os.path.join(FW, 'templates', 'OPNsense', 'IPFW', '+TARGETS'), 'w').close()
with open(os.path.join(FW, 'actions.d', 'actions_filter.conf'), 'w') as h:
    h.write('[reload]\ncommand:x\n[refresh_aliases]\ncommand:y\n')
with open(os.path.join(FW, 'inc', 'filter.inc'), 'w') as h:
    h.write('<?php\nfunction filter_configure_sync($verbose = false)\n{\n}\n')
with open(os.path.join(FW, 'text.py'), 'w') as h:
    h.write('class BaseBlocklistHandler:\n')
present = os.path.join(FW, 'text.py')
core.ACTIONS = os.path.join(FW, 'actions.d')
core.TEMPLATES = os.path.join(FW, 'templates')
core.PHP_TREES = (os.path.join(FW, 'inc'),)
core.CAPTIVE_DB = os.path.join(FW, 'none.sqlite')
entries = [
    {'section': 'files', 'entry': present, 'part': 'a'},
    {'section': 'files', 'entry': os.path.join(FW, 'gone'), 'part': 'b'},
    {'section': 'configd', 'entry': 'filter reload skip_alias', 'part': 'a'},
    {'section': 'configd', 'entry': 'filter flush', 'part': None},
    {'section': 'templates', 'entry': 'OPNsense/IPFW', 'part': 'a'},
    {'section': 'templates', 'entry': 'OPNsense/Shaper', 'part': None},
    {'section': 'functions', 'entry': 'filter_configure_sync', 'part': 'a'},
    {'section': 'functions', 'entry': 'interfaces_gone', 'part': None},
    {'section': 'texts', 'entry': present + ': class BaseBlocklistHandler', 'path': present, 'text': 'class BaseBlocklistHandler', 'part': 'a'},
    {'section': 'texts', 'entry': present + ': def get_policies', 'path': present, 'text': 'def get_policies', 'part': None},
    {'section': 'captiveportal', 'entry': 'cp_clients.zoneid', 'part': 'a'},
    {'section': 'classes', 'entry': 'OPNsense\\Firewall\\Plugin::registerFilterRule', 'part': 'a'},
    {'section': 'classes', 'entry': 'OPNsense\\Gone', 'part': None},
]
core._data = {'plugin': 'os-fake', 'parts': {'a': 'part a', 'b': 'part b'}, 'opnsense': entries}
core.probe = lambda: {'classes': [{'entry': 'OPNsense\\Firewall\\Plugin::registerFilterRule', 'ok': True},
                                  {'entry': 'OPNsense\\Gone', 'ok': False, 'reason': 'no such class'}]}
got = {x['id']: x for x in core.opnsense_checks()}
ok(got['opnsense-a']['ok'], 'every entry of part a there: its check passes (a file, configd with a parameter, a '
   'template, a function, a text, a class and its method; the captive portal with no database not looked at)')
ok(not got['opnsense-b']['ok'] and 'gone' in got['opnsense-b']['reason'], 'a file gone fails its own part')
ok(not got['opnsense']['ok'] and all(w in got['opnsense']['reason'] for w in ('filter flush', 'OPNsense/Shaper', 'interfaces_gone',
                                                                             'def get_policies', 'OPNsense\\Gone')),
   'what is gone of no part is named in the warning: an action, a template, a function, a text, a class')
try:
    import sqlite3
    db = os.path.join(FW, 'cp.sqlite')
    sqlite3.connect(db).execute('CREATE TABLE cp_clients (zoneid INTEGER, sessionid TEXT)')
    core.CAPTIVE_DB = db
    core._data['opnsense'] = [{'section': 'captiveportal', 'entry': 'cp_clients.zoneid', 'part': 'a'},
                              {'section': 'captiveportal', 'entry': 'cp_clients.gone', 'part': 'b'}]
    got = {x['id']: x for x in core.opnsense_checks()}
    ok(got['opnsense-a']['ok'] and not got['opnsense-b']['ok'], 'the captive portal\'s columns, read from its database')
    core.CAPTIVE_DB = os.path.join(FW, 'opened.sqlite')
    with open(core.CAPTIVE_DB, 'w'):
        pass
    ok(all(x['ok'] for x in core.opnsense_checks()),
       'a database without a table, as OPNsense\'s Sessions page makes it where no zone was ever used, is no database')
    with open(core.CAPTIVE_DB, 'w') as h:
        h.write('not a database\n' * 100)
    ok(all(x['ok'] is None for x in core.opnsense_checks()), 'one that cannot be read, as while a writer holds it, has no answer')
    os.remove(core.CAPTIVE_DB)
    os.mkdir(core.CAPTIVE_DB)
    ok(all(x['ok'] is None and 'doubt' not in x for x in core.opnsense_checks()), 'nor has one that cannot be opened')
except ImportError:
    ok(True, 'no sqlite3 here: the captive portal\'s columns not looked at')

# ----------------------------------------------------------------- the dry run's judgement of rules
# As opnsense/core 26.7's FilterRule writes them (its Rule::ruleToText(), rendered by its own classes).
GOOD = {'conf': {'type': 'block', 'direction': 'in', 'quick': True, 'ipprotocol': 'inet', 'from': '<t_over>',
                 'to': '(self)', 'to_not': True, 'descr': 'X: a host'},
        'text': '#debug:Gateway not allowed for block rules\nblock in quick inet from {<t_over>} to {!(self)} '
                'label "06dfcbe76b33f4b79bce300437b3324c" # X: a host\n'}
PORTS = {'conf': {'type': 'block', 'direction': 'in', 'quick': True, 'protocol': 'tcp', 'from': '<t_over>', 'to': '(self)',
                  'to_port': '1:52', 'descr': 'X: ports'},
         'text': 'block in quick inet proto tcp from {<t_over>} to {(self)} port {1:52} label "c8" # X: ports\n'}
ON = {'conf': {'type': 'pass', 'direction': 'in', 'quick': True, 'interface': 'lan', 'protocol': '2', 'descr': 'X: igmp'},
      'text': 'pass in quick on igb1 inet proto 2 from {any} to {any} keep state label "a1" # X: igmp\n'}
ok(core.judge(GOOD) == [] and core.judge(PORTS) == [] and core.judge(ON) == [], 'rules written as given pass')
lost = dict(GOOD, text=GOOD['text'].replace('{<t_over>}', '{any}'))
ok(any('without <t_over>' in p for p in core.judge(lost)), 'a table OPNsense dropped - a block of everything - fails')
ok(any('without <t_over>' in p for p in core.judge(dict(GOOD, text=GOOD['text'].replace('<t_over>', '<t_other>')))), 'another table written fails')
ok(any('without <t_over>' in p for p in core.judge(dict(PORTS, conf=dict(PORTS['conf'], to=''),
                                                        text='block in quick inet proto tcp from {any} to {<t_over>} port {1:52} # X: ports\n'))),
   'a table written on the other side fails')
NAMED = dict(PORTS, conf=dict(PORTS['conf'], **{'from': '<t_over>,lan', 'to': '<t_mine>'}),
             text='block in quick inet proto tcp from {<t_over>, (igb1:network)} to {<t_mine>} port {1:52} # X: ports\n')
ok(core.judge(NAMED) == [], 'a table beside an interface\'s net, written as given, passes')
ok(any('without <t_over> as what it matches from' in p for p in core.judge(dict(
    NAMED, text='block in quick inet proto tcp from {(igb1:network)} to {<t_mine>, <t_over>} port {1:52} # X: ports\n'))),
   'the table written on the other side than it was given for fails, a net beside it or not')
ok(any('"not"' in p for p in core.judge(dict(GOOD, text=GOOD['text'].replace('{!(self)}', '{(self)}')))), 'a "not" dropped fails')
ok(any('no interface' in p for p in core.judge(dict(ON, text=ON['text'].replace('on igb1 ', '')))), 'an interface dropped fails')
ok(any('not block' in p for p in core.judge(dict(GOOD, text=GOOD['text'].replace('block in', 'pass in')))), 'a block written as a pass fails')
ok(any('direction' in p for p in core.judge(dict(GOOD, text=GOOD['text'].replace('block in', 'block out')))), 'a direction turned fails')
ok(any('quick' in p for p in core.judge(dict(GOOD, text=GOOD['text'].replace(' quick', '')))), 'quick dropped fails')
ok(any('protocol' in p for p in core.judge(dict(PORTS, text=PORTS['text'].replace('proto tcp ', '')))), 'a protocol dropped fails')
BOTH = dict(PORTS, conf=dict(PORTS['conf'], protocol='TCP/UDP'), text=PORTS['text'].replace('proto tcp ', 'proto {tcp udp} '))
ok(core.judge(BOTH) == [], 'TCP/UDP, one choice of OPNsense\'s, is written as the list of both, and passes')
ok(any('protocol' in p for p in core.judge(dict(BOTH, text=PORTS['text']))), 'one of the two dropped fails')
ok(any('every port' in p for p in core.judge(dict(PORTS, text=PORTS['text'].replace(' port {1:52}', '')))),
   'a port dropped - a block of every port - fails')
ok(any('port to 1:5, not 1:52' in p for p in core.judge(dict(PORTS, text=PORTS['text'].replace('1:52', '1:5')))),
   'another port written fails')
ok(any('every port' in p for p in core.judge(dict(PORTS, text=PORTS['text'].replace(' port {1:52}', '').replace(
    'from {<t_over>}', 'from {<t_over>} port {1:52}')))), 'a port written on the other side fails')
for given, written in ((22, '{22}'), ('5060-5070', '{5060:5070}'), ('sip_ports', '$sip_ports'), ('https', '{https}'), ('any', '')):
    ok(core.judge(dict(PORTS, conf=dict(PORTS['conf'], to_port=given),
                       text=PORTS['text'].replace(' port {1:52}', written and ' port ' + written))) == [],
       'a port given as %s and written %s passes' % (given, written or 'as none'))
ok(core.judge(dict(PORTS, conf=dict(PORTS['conf'], from_port='1024:65535'), text=PORTS['text'].replace(
    'from {<t_over>}', 'from {<t_over>} port {1024:65535}'))) == [], 'ports on both sides pass')
ok(core.judge(dict(GOOD, text='# ' + GOOD['text'].splitlines()[1])) == [], 'a rule OPNsense commented out is not looked at')
# Block rules OPNsense could not place, as opnsense/core 26.7.10 writes them where Rule.php no longer takes a
# table as it is given (the lab's break of its literal table, 2026-12-02): commented out, after the reason.
SHUT_IN = {'conf': {'type': 'block', 'direction': 'in', 'quick': True, 'ipprotocol': 'inet', 'from': '<t_over>',
                    'descr': 'X: in'},
           'text': '#debug:Unable to convert address, see from for details\n'
                   '# block in quick inet from {"<t_over>"} to {any} label "27" # X: in\n'}
SHUT_OUT = {'conf': {'type': 'block', 'direction': 'out', 'log': True, 'quick': True, 'ipprotocol': 'inet6',
                     'to': '<t_over>', 'descr': 'X: out'},
            'text': '#debug:Unable to convert address, see to for details\n'
                    '# block out log quick inet6 from {any} to {"<t_over>"} label "04" # X: out\n'}
OUT = {'conf': dict(SHUT_OUT['conf'], descr='X: out, written'),
       'text': 'block out log quick inet6 from {any} to {<t_over>} label "05" # X: out, written\n'}
NO_IF = {'conf': dict(GOOD['conf'], interface='opt9', descr='X: on opt9'),
         'text': '#debug:Interface opt9 not found\n# block in quick on ##opt9## inet from {<t_over>} to {!(self)} '
                 'label "a9" # X: on opt9\n'}
got = core.unplaced([SHUT_IN, SHUT_OUT])
ok(core.judge(SHUT_IN) == [] and len(got) == 2 and '"block in"' in got[0] and '"block out"' in got[1]
   and 'Unable to convert address, see from for details' in got[0] and 'X: out' in got[1],
   'every block rule of a direction written commented out fails, with the reason OPNsense gave')
got = core.unplaced([SHUT_IN, OUT, dict(SHUT_OUT, conf=dict(SHUT_OUT['conf'], direction='any'))])
ok(len(got) == 2 and '"block in"' in got[0] and '"block"' in got[1] and 'X: out' in got[1],
   'directions apart: "any" is its own, an out rule written does not cover it')
ok(core.unplaced([GOOD, SHUT_IN, OUT, SHUT_OUT]) == [],
   'a block rule commented out among others of its direction written - the owner\'s - fails nothing')
ok(core.unplaced([dict(SHUT_IN, conf=dict(SHUT_IN['conf'], direction=''))])[0].startswith('every "block in"'),
   'no direction given is "in", as OPNsense writes it')
ok(core.unplaced([dict(SHUT_IN, conf=dict(SHUT_IN['conf'], disabled=True))]) == []
   and core.unplaced([dict(SHUT_IN, conf=dict(SHUT_IN['conf'], disabled='0'))]) != [],
   'a rule the plugin gave disabled is not counted, one given disabled "0" - not disabled to PHP - is')
ok(core.unplaced([NO_IF]) == [] and core.unplaced([dict(NO_IF, conf=dict(NO_IF['conf'], interface='lan,opt9'),
                                                  text=NO_IF['text'] + SHUT_IN['text'])]) != [],
   'a line commented out only because its interface is not there is not counted; another line of the rule is')
ok(core.unplaced([dict(NO_IF, text=NO_IF['text'].replace('#debug:Interface opt9 not found',
                                                         '#debug:Unable to convert address, see from for details|'
                                                         'Interface opt9 not found'))]) == [],
   'nor where OPNsense gives the interface beside another reason: the interface is the owner\'s')
ok(core.unplaced([dict(SHUT_IN, text='# block in quick inet from {<t_over>} to {any} # X: in\n')])
   == ['every "block in" rule written commented out, blocking nothing (no reason given): X: in'],
   'a line commented out without a reason counts, and the reason says so')
ok(core.unplaced([ON, dict(ON, text='# ' + ON['text'])]) == [], 'pass rules are not counted')
core._data = {'firewall': {'part': 'a', 'marker': 'X: '}, 'parts': {'a': 'part a'}}
core.PLUGIN = None
core.probe = lambda: {'firewall': {'rules': [GOOD, lost], 'error': 'refused', 'stopped': None}}
r = core.rules_check()
ok(r['part'] == 'a' and not r['ok'] and 'the hook stopped: refused' in r['reason'] and '<t_over>' in r['reason'] and r['wrong'] is True,
   'rules-render fails on what the hook caught and on a rule written wrong, and marks the second')
core.probe = lambda: {'firewall': {'rules': [SHUT_IN, SHUT_OUT], 'error': None, 'stopped': None}}
r = core.rules_check()
ok(r['part'] == 'a' and not r['ok'] and '"block in"' in r['reason'] and '"block out"' in r['reason'] and 'wrong' not in r,
   'rules-render fails where every block rule was written commented out: the part blocks nothing')
core.probe = lambda: {'unlooked': 'config.inc could not be loaded', 'short': '', 'doubt': True}
r = core.rules_check()
ok(r['ok'] is None and 'config.inc' in r['reason'] and r['doubt'] is True, 'rules-render is in doubt where OPNsense\'s files could not be loaded')
core.probe = lambda: {'unlooked': 'ended by signal 9', 'at': 'firewall'}
ok(core.rules_check().get('doubt') is True, 'and where the kernel ended PHP at the hook')
core.probe = lambda: {'unlooked': 'ended by signal 9', 'at': 'class A'}
r = core.rules_check()
ok(r['ok'] is None and 'doubt' not in r, 'where it ended PHP before it came to the hook there is no answer and no doubt')
core.probe = lambda: {'firewall': {'rules': [], 'error': None, 'stopped': None, 'unlooked': 'not set up'}}
r = core.rules_check()
ok(r['ok'] is None and r['doubt'] is True, 'in doubt too where OPNsense\'s own plugin system could not be set up')
core.probe = lambda: {'firewall': {'rules': [lost], 'error': None, 'stopped': None}, 'short': 'PHP runs without gettext'}
r = core.rules_check()
ok(r['ok'] is False and r['wrong'] is True, 'a rule written wrong has failed at once by a PHP without an extension too: pf would get it so')
for told in ({'rules': [GOOD], 'error': 'refused'}, {'rules': [], 'stopped': 'undefined function'}, {'rules': [SHUT_IN]}):
    core.probe = lambda told=told: {'firewall': dict({'error': None, 'stopped': None}, **told), 'short': 'PHP runs without gettext'}
    r = core.rules_check()
    ok(r['ok'] is None and r['doubt'] is True and r['reason'].startswith('PHP runs without gettext: '), 'what else failed by such a PHP is in doubt: %s' % r['reason'])
core.probe = lambda: {'firewall': {'rules': [GOOD], 'error': None, 'stopped': None}, 'short': 'PHP runs without gettext'}
ok(core.rules_check()['ok'] is True, 'while what passes there passes')
core._data = {'opnsense': [{'section': 'classes', 'entry': 'A', 'part': 'a'}, {'section': 'classes', 'entry': 'B', 'part': 'b'},
                           {'section': 'files', 'entry': '/nonexistent/x', 'part': 'b'}], 'parts': {'a': 'part a', 'b': 'part b'},
              'models': ['M', 'N']}
core.probe = lambda: {'classes': [], 'models': [{'class': 'M', 'ok': False, 'reason': 'x'}], 'unlooked': 'killed', 'short': ''}
got = {x['id']: x for x in core.opnsense_checks()}
ok(got['opnsense-a']['ok'] is None and got['opnsense-a']['reason'] == 'killed', 'a class the probe did not come to has no answer')
ok(got['opnsense-b']['ok'] is False and '/nonexistent/x' in got['opnsense-b']['reason'] and 'killed' not in got['opnsense-b']['reason'],
   'beside an entry that is gone the part\'s check is failed all the same')
ok(core.models()['ok'] is None, 'and a model it did not come to has none')
ok('doubt' not in got['opnsense-a'], 'one it did not come to for want of memory is not in doubt')
for told, words in (({'at': 'class A'}, 'the one it was ended at'), ({'doubt': True}, 'where PHP was not started, each')):
    core.probe = lambda told=told: dict({'classes': [{'entry': 'B', 'ok': True}], 'unlooked': 'killed'}, **told)
    ok({x['id']: x for x in core.opnsense_checks()}['opnsense-a'].get('doubt') is True, '%s is' % words)
core.probe = lambda: {'classes': [{'entry': 'A', 'ok': False, 'reason': 'no such class'}, {'entry': 'B', 'ok': True}], 'short': 'PHP runs without dom'}
got = {x['id']: x for x in core.opnsense_checks()}
ok(got['opnsense-a']['ok'] is None and 'PHP runs without dom: no such class' == got['opnsense-a']['reason'] and got['opnsense-a']['doubt'] is True,
   'a class not loaded by a PHP without an extension: in doubt')
core.probe = lambda: {'classes': [{'entry': 'A', 'ok': False, 'reason': 'no such class'}, {'entry': 'B', 'ok': True}], 'short': ''}
ok({x['id']: x['ok'] for x in core.opnsense_checks()} == {'opnsense-a': False, 'opnsense-b': False}, 'by a whole PHP: failed')
real_run = core.run
core.run = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, '%s{"at": "class A"}\n%s{"classes": {"ent' % ((core.PROBED,) * 2), '')
ok(core.probe_run([], 9)[0] == [{'at': 'class A'}], 'a line of the probe that was cut short is no answer')
core.run = real_run

# ------------------------------------------------------------------- the record, look after look
importlib.reload(core)
real_probe = core.probe
fake_core()
core.probe = real_probe
PROBES = []
core.probed = lambda: PROBES.append(1) or {'firewall': {'rules': [lost], 'error': None, 'stopped': None}}
core._data['firewall'] = {'part': 'a', 'marker': 'X: '}
afresh()
Fake.answers, Fake.uses, Fake.left = {}, {}, set()
r = core.selfcheck('boot', now=90000)
ok(len(PROBES) == 2 and list(r['off']) == ['a'] and [x['id'] for x in r['checks']].count('rules-render') == 1,
   'PHP is asked again for the second look at a failed check, and its result is taken once')
LOGGED.clear()
r = core.selfcheck('boot', now=90100)
ok(len(PROBES) == 3 and r['off']['a']['since'] == 90000 and [p for p, m in LOGGED if m.startswith('part a')] == [ERR],
   'still off at a boot: PHP asked once, since when kept, its error line again')
printed = []
core.print = lambda *a, **k: printed.append(json.loads(a[0]))
core.main(['--status'], Fake)
ok(printed == [core.record()] and printed[0]['run'] == 90100, '--status prints the last record as it is')
del core.print


def found(cid, part, good=False):
    return {'id': cid, 'part': part, 'ok': good, 'reason': '' if good else 'x'}


off, entered, left = core.decide({}, [found('a1', 'a', True), found('a2', 'a'), found('b1', 'b', True), found('w1', None)], 100, '26.7.10')
ok(off == {'a': {'since': 100, 'checks': ['a2'], 'opnsense': '26.7.10'}} and entered == ['a'] and left == [],
   'decide(): the part of the failed check goes off, by that check, on that version')
off, entered, left = core.decide(off, [found('a2', 'a'), found('a1', 'a')], 200, '26.7.11')
ok(off == {'a': {'since': 100, 'checks': ['a2', 'a1'], 'opnsense': '26.7.10'}} and entered == left == [],
   'decide(): still off, since when and the version it went off on are kept, the checks failing now named')
ok(core.decide(off, [found('a1', 'a', True)], 300, '') == ({}, [], ['a']), 'decide(): every check of its own passing, it is back on')
ok(core.decide({}, [found('w1', None)], 400, '') == ({}, [], []), 'decide(): a check of no part switches nothing off')
ok(core.decide({'gone': {'since': 1}}, [], 500, '') == ({}, [], []), 'decide(): a part in the record that this version does not have is neither kept nor said back on')
ok(core.decide({'b': 'bad'}, [found('b1', 'b')], 600, '')[0]['b']['since'] == 600, 'decide(): the record of a part not as written is taken as new')
importlib.reload(core)

# ------------------------------------------------------------------------------ PHP: the status, the hook
PHP = shutil.which('php')
if PHP is None:
    ok(True, 'no php here: the status, the hook\'s reading and the probe are not run')
else:
    status = os.path.join(ROOT, 'src', 'opnsense', 'mvc', 'app', 'library', 'OPNsense', 'System', 'Status',
                          '%sStatus.php' % CONF['status'])
    rec = os.path.join(WORK, 'status.json')
    harness = r'''<?php
namespace OPNsense\System { abstract class AbstractStatus { public $internalPriority; public $internalPersistent;
  public $internalTitle; public $internalLocation; public $internalStatus = 'OK'; public $internalTimestamp;
  public $internalMessage = ''; } class SystemStatusCode { const WARNING = 'WARNING'; } }
namespace { if (!function_exists('gettext')) { function gettext($s) { return $s; } } define('%s_SELFCHECK_STATUS', $argv[2]); require $argv[1];
  $c = new OPNsense\System\Status\%sStatus(); $c->collectStatus();
  echo json_encode([$c->internalStatus, $c->internalMessage, $c->internalLocation, $c->internalPersistent]); }
''' % (CONF.get('prefix', CONF['scripts']).upper(), CONF['status'])
    hfile = os.path.join(WORK, 'status-harness.php')
    with open(hfile, 'w') as h:
        h.write(harness)

    def status_of(record):
        with open(rec, 'w') as h:
            json.dump(record, h)
        out = subprocess.run([PHP, hfile, status, rec], capture_output=True, text=True)
        return json.loads(out.stdout) if out.returncode == 0 else ['error', out.stderr]

    says = {'off': 'Switched off until a later check passes', 'late': 'is not done yet and is tried every hour',
            'failing': 'Nothing was switched off'}
    for key, some in (('off', GOES_OFF), ('failing', WARNS)):
        if not some:
            continue
        part, label = some[0], CONF['parts'][some[0]]['label']
        s = status_of({key: {part: {'since': 1, 'checks': ['x'], 'in_use': True}}})
        ok(s[0] == 'WARNING' and label in s[1] and [k for k in says if says[k] in s[1]] == [key] and s[2] == CONF['location'] and
           s[3] is True, 'OPNsense\'s status warns, names the part, links to the page and stays: %s' % s[:2])
        ok(status_of({key: {part: {'since': 1, 'in_use': False}}})[0] == 'OK', 'a part not in use is left out of the status')
        ok(status_of({key: {}})[0] == 'OK', 'nothing %s, nothing said' % key)
        s = status_of({key: {}, 'due': {part: 1}, 'in_use': {part: True}})
        ok(s[0] == 'WARNING' and label in s[1] and [k for k in says if says[k] in s[1]] == ['late' if key == 'off' else key],
           'a part whose switching on is still due is named too, and not said to be off: %s' % s[1])
        ok(status_of({key: {}, 'due': {part: 1}, 'in_use': {part: False}})[0] == 'OK', 'and left out where it is not in use')
        if key == 'off':
            s = status_of({'off': {part: {'since': 1, 'in_use': True}}, 'due': {part: 1}})
            ok(label in s[1] and [k for k in says if says[k] in s[1]] == ['late'],
               'one whose switching off was not done is not said to be off: %s' % s[1])
            ok(status_of({'off': {part: {'since': 1, 'in_use': False}}, 'due': {part: 1}})[0] == 'OK', 'nor one not in use')
    if GOES_OFF and WARNS:
        s = status_of({'off': {GOES_OFF[0]: {'since': 2}}, 'failing': {WARNS[0]: {'since': 1}}})
        ok(all(CONF['parts'][p]['label'] in s[1] for p in (GOES_OFF[0], WARNS[0])) and
           [k for k in says if says[k] in s[1]] == ['off', 'failing'],
           'one off and one failing: each said in its own way')

    if GOES_OFF and (CONF.get('firewall') or CONF.get('hook')):
        part = GOES_OFF[0]
        hook = os.path.join(ROOT, 'src', 'etc', 'inc', 'plugins.inc.d', '%s.inc' % (CONF.get('hook') or CONF['scripts']))
        p = CONF.get('prefix') or CONF['scripts']
        hh = os.path.join(WORK, 'hook-harness.php')
        with open(hh, 'w') as h:
            h.write('<?php\ndefine("%s_SELFCHECK_RECORD", $argv[2]);\nrequire $argv[1];\n'
                    'echo json_encode([%s_selfcheck_off("%s"), %s_selfcheck_off("nopart")]);\n' % (p.upper(), p, part, p))
        with open(rec, 'w') as h:
            json.dump({'off': {part: {'since': 1}}}, h)
        out = subprocess.run([PHP, hh, hook, rec], capture_output=True, text=True)
        ok(out.stdout.strip() == '[true,false]', 'the hook reads the record: %s off, nothing else (%s)' % (part, out.stdout.strip() or out.stderr.strip()[-200:]))
        out = subprocess.run([PHP, hh, hook, ''], capture_output=True, text=True)
        ok(out.stdout.strip() == '[false,false]', 'with the record not read, nothing is off (the dry run)')

    # the probe, through a stand-in of OPNsense's legacy files and of the firewall's plugin system
    inc = os.path.join(WORK, 'inc')
    os.makedirs(inc, exist_ok=True)
    for name in ('config.inc', 'util.inc', 'interfaces.inc'):
        open(os.path.join(inc, name), 'w').write('<?php\n')
    open(os.path.join(inc, 'filter.inc'), 'w').write(r'''<?php
namespace OPNsense\Firewall { class Plugin { private $r = [];
  public function registerFilterRule($prio, $conf) { if (!empty($conf['refuse'])) { throw new \Exception('refused'); } $this->r[] = [$prio, $conf]; }
  public function iterateFilterRules() { foreach ($this->r as [$p, $c]) { yield $p => new Rule($c); } }
  public function outputNatRules() { return "rdr on igb0 X: nat\nrdr other\n"; } }
  class Rule { private $c; public function __construct($c) { $this->c = $c; } public function getRawRule() { return $this->c; }
  public function __toString() { return $this->c['type'] . " in quick from {" . ($this->c['from'] ?? 'any') . "} to {any} # " . $this->c['descr'] . "\n"; } } }
namespace { function filter_core_get_initialized_plugin_system() { return new OPNsense\Firewall\Plugin(); } }
''')
    open(os.path.join(inc, 'hook.inc'), 'w').write(r'''<?php
function fake_firewall($fw) {
  if (FAKE_SELFCHECK_RECORD !== '') { return; }
  $fw->registerFilterRule(1, ['type' => 'block', 'from' => '<fake>', 'descr' => 'X: mine']);
  $fw->registerFilterRule(1, ['type' => 'pass', 'descr' => 'core: not mine']);
  try { $fw->registerFilterRule(1, ['refuse' => 1]); } catch (\Throwable $e) { $GLOBALS['fake_selfcheck_error'] = $e->getMessage(); }
}
''')
    # classes that end PHP where they are loaded: one that does not compile, one that runs out of memory, one that
    # never ends, one the kernel ends, one that exits
    broken = {'Broken': 'class Base { public function f($a = false, $b = null) {} } class Broken extends Base { public function f($a = false) {} }',
              'Big': 'class Big { public function __construct() { ini_set("memory_limit", "16M"); $a = []; while (true) { $a[] = str_repeat("x", 65536); } } }',
              'Slow': 'class Slow { public function __construct() { sleep(60); } }',
              'Killed': 'class Killed { public function __construct() { exec("kill -9 " . getmypid()); sleep(5); } }',
              'Leaves': 'class Leaves { public function __construct() { exit(0); } }',
              'Crashes': 'class Crashes { public function __construct() { exec("kill -11 " . getmypid()); sleep(5); } }'}
    for name, code in broken.items():
        open(os.path.join(inc, name + '.php'), 'w').write('<?php\nnamespace OPNsense;\n' + code + '\n')
    open(os.path.join(inc, 'config.inc'), 'w').write(
        '<?php\nspl_autoload_register(function ($c) { $f = __DIR__ . "/" . basename(str_replace("\\\\", "/", $c)) . ".php";\n'
        '    if (is_file($f)) { require $f; } });\necho "what a file of OPNsense prints itself\\n";\n')
    data = {'opnsense': [{'section': 'classes', 'entry': 'OPNsense\\Firewall\\Plugin::registerFilterRule'},
                         {'section': 'classes', 'entry': 'OPNsense\\Firewall\\Plugin::gone'},
                         {'section': 'classes', 'entry': 'OPNsense\\Gone'}],
            'firewall': {'hook': os.path.join(inc, 'hook.inc'), 'function': 'fake_firewall', 'marker': 'X: ',
                         'error': 'fake_selfcheck_error', 'constant': 'FAKE_SELFCHECK_RECORD', 'nat': True,
                         'samples': [{'prio': 2, 'conf': {'type': 'block', 'from': '<sample>', 'descr': 'X: sample'}}]},
            'models': ['OPNsense\\Firewall\\Plugin', 'OPNsense\\Gone']}
    importlib.reload(core)
    core.PROBE = os.path.join(SCRIPTS, 'selfcheck_probe.php')
    core.DATA = os.path.join(WORK, 'data.json')
    core.PHP = os.path.join(WORK, 'php')

    def probed(some, folder=inc, more=''):
        """The probe's answer as the core takes it, over the stand-ins, with these data."""
        json.dump(some, open(core.DATA, 'w'))
        with open(core.PHP, 'w') as h:
            h.write('#!/bin/sh\nexec %s -d include_path=%s %s "$@"\n' % (PHP, folder, more))
        os.chmod(core.PHP, 0o755)
        return core.probed()

    a = probed(data)
    cl = {c['entry']: c['ok'] for c in a['classes']}
    ok(cl == {'OPNsense\\Firewall\\Plugin::registerFilterRule': True, 'OPNsense\\Firewall\\Plugin::gone': False, 'OPNsense\\Gone': False},
       'the probe loads the classes and their methods: %s' % (cl or a))
    fw = a['firewall'] or {}
    ok([r['conf']['descr'] for r in fw.get('rules', [])] == ['X: mine', 'X: sample'] and fw.get('error') == 'refused' and
       fw.get('nat') == ['rdr on igb0 X: nat'], 'the probe\'s dry run: the plugin\'s rules and samples, the hook\'s error, its NAT lines (%s)' % fw)
    ok([m['ok'] for m in a['models']] == [True, False] and a['unlooked'] == a['short'] == '', 'the probe constructs the models')
    a = probed(data, folder=os.path.join(WORK, 'none'))
    ok('could not be loaded' in a['unlooked'] and a['classes'] == [] and a['firewall'] is None and a['doubt'] is True,
       'OPNsense\'s files missing: all of it in doubt: %s' % a['unlooked'])

    def model(name):
        return dict(data, models=['OPNsense\\Firewall\\Plugin', 'OPNsense\\' + name, 'OPNsense\\Gone'])

    def sound(a):
        return len(a['classes']) == 3 and len((a['firewall'] or {}).get('rules', [])) == 2

    a = probed(model('Broken'))
    says = {m['class']: (m['ok'], m['reason']) for m in a['models']}
    ok(sound(a) and [says[c][0] for c in ('OPNsense\\Firewall\\Plugin', 'OPNsense\\Broken', 'OPNsense\\Gone')] == [True, False, False]
       and 'must be compatible' in says['OPNsense\\Broken'][1] and says['OPNsense\\Gone'][1] == 'no such class' and a['unlooked'] == '',
       'a model that does not compile ends PHP: that one failed, the classes, the rules and the model after it have their answers (%s)' % says)
    a = probed(model('Leaves'))
    says = {m['class']: m['reason'] for m in a['models']}
    ok(sound(a) and 'ended by itself' in says['OPNsense\\Leaves'] and says['OPNsense\\Gone'] == 'no such class', 'one that ends PHP by itself: the same')
    def hook(name, body):
        path = os.path.join(inc, name + '.inc')
        open(path, 'w').write('<?php\nfunction fake_firewall($fw) { ' + body + ' }\n')
        return dict(data, firewall=dict(data['firewall'], hook=path))

    ends = {'Big': 'ini_set("memory_limit", "16M"); $a = []; while (true) { $a[] = str_repeat("x", 65536); }', 'Slow': 'sleep(60);',
            'Crashes': 'exec("kill -11 " . getmypid()); sleep(5);', 'Killed': 'exec("kill -9 " . getmypid()); sleep(5);'}
    for name, words, limit in (('Big', 'Allowed memory size', 180), ('Crashes', 'ended by signal 11', 180), ('Slow', 'not ended within 4 seconds', 4)):
        core.PROBE_TIMEOUT = limit
        a = probed(model(name))
        says = {m['class']: (m['ok'], m['reason']) for m in a['models']}
        ok(sound(a) and says['OPNsense\\' + name][0] is False and words in says['OPNsense\\' + name][1] and says['OPNsense\\Gone'][1] == 'no such class'
           and a['unlooked'] == '', '%s at a model: that one failed, the one after it has its answer (%s)' % (words, says))
        a = probed(hook(name, ends[name]))
        ok(len(a['classes']) == 3 and words in ((a['firewall'] or {}).get('stopped') or '') and len(a['models']) == 2 and a['unlooked'] == '',
           '%s at the hook: every filter reload would end there, so it failed: %s' % (words, a['firewall']))
    a = probed(dict(hook('Slow', ends['Slow']), models=['OPNsense\\Slow', 'OPNsense\\Gone']))
    ok(a['firewall']['stopped'] and a['models'] == [] and 'not ended within 2 seconds, at model OPNsense\\Slow' in a['unlooked'] and
       (a['doubt'], a['at']) == (False, 'model OPNsense\\Slow'), 'a second one that does not end has no whole half of the time: in doubt, and the rest no answer')
    open(os.path.join(inc, 'Late.php'), 'w').write('<?php\nnamespace OPNsense;\nsleep(3);\nclass Late {}\n')
    a = probed(dict(hook('Slow', ends['Slow']), opnsense=[{'section': 'classes', 'entry': 'OPNsense\\Late'}]))
    ok([c['ok'] for c in a['classes']] == [True] and a['firewall'] is None and (a['doubt'], a['at']) == (False, 'firewall'),
       'a hook the time ran out at, most of it gone before: in doubt, not failed (%s)' % a['unlooked'])
    core.PROBE_TIMEOUT = 180
    for a, at in ((probed(model('Killed')), 'model OPNsense\\Killed'), (probed(hook('Killed', ends['Killed'])), 'firewall')):
        ok(len(a['classes']) == 3 and 'ended by signal 9, at ' + at in a['unlooked'] and (a['doubt'], a['at']) == (False, at),
           'ended by the kernel: what was said before it stands, the one it was at is in doubt, the rest has no answer: %s' % a['unlooked'])
    # memory the system did not give: PHP 8.5 says so on stderr and runs nothing more, one before it ends by an error
    for name, body in (('NoRoom', 'ini_set("memory_limit", "-1"); $a = str_repeat("x", 1 << 47);'),
                       ('NoRoomBefore', 'trigger_error("Out of memory (allocated 2) (tried to allocate 1)", E_USER_ERROR);')):
        a = probed(hook(name, body))
        ok(a['firewall'] is None and 'Out of memory' in a['unlooked'] and (a['doubt'], a['at']) == (False, 'firewall'),
           'memory the system did not give: the same (%s: %s)' % (name, a['unlooked']))
    a = probed(dict(data, opnsense=[{'section': 'classes', 'entry': 'OPNsense\\Broken'}] + data['opnsense']))
    ok(len(a['classes']) == 4 and not a['classes'][0]['ok'] and a['classes'][1]['ok'] and len(a['firewall']['rules']) == 2,
       'a class that does not compile fails itself alone')
    open(os.path.join(inc, 'exits.inc'), 'w').write('<?php\nfunction fake_firewall($fw) { exit(1); }\n')
    a = probed(dict(data, firewall=dict(data['firewall'], hook=os.path.join(inc, 'exits.inc'))))
    ok(len(a['classes']) == 3 and 'ended by itself' in a['firewall']['stopped'] and len(a['models']) == 2, 'a hook that ends PHP fails the dry run, as it would end a filter reload')
    a = probed(data, more='-d extension=/nonexistent/simplexml.so')
    ok(sound(a) and '/nonexistent/simplexml.so' in a['short'], 'PHP without an extension it is told to load: said beside its answers: %s' % a['short'])
    core.PROBE_RUNS = 1
    a = probed(model('Broken'))
    ok('ended 1 times' in a['unlooked'] and a['doubt'] is True, 'it is run again for the rest PROBE_RUNS times at the most, and that is in doubt')
    with open(core.PHP, 'w') as h:
        h.write('#!/bin/sh\necho \'ld-elf.so.1: Shared object "libxml2.so.16" not found, required by "php"\' >&2\nexit 1\n')
    a = core.probed()
    ok('libxml2.so.16' in a['unlooked'] and a['doubt'] is True, 'a PHP that does not start: all of it in doubt: %s' % a['unlooked'])
    core.PHP = os.path.join(WORK, 'no-php')
    a = core.probed()
    ok(a['unlooked'] != '' and a['doubt'] is True, 'and where there is none')
    with open(os.path.join(WORK, 'killed-php'), 'w') as h:
        h.write('#!/bin/sh\nkill -9 $$\n')
    os.chmod(os.path.join(WORK, 'killed-php'), 0o755)
    core.PHP = os.path.join(WORK, 'killed-php')
    a = core.probed()
    ok('ended by signal 9' in a['unlooked'] and (a['doubt'], a['at']) == (False, ''), 'one the kernel ended as it started: no answer, and no doubt')

shutil.rmtree(WORK, ignore_errors=True)
print('%d failed' % len(FAILED) if FAILED else 'all passed')
sys.exit(1 if FAILED else 0)
