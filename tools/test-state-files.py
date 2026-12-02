#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 Abdelmonem Awad <eg2@live.com>
"""The state files' temporaries (os-fanctl #64): a state file is written through '<name>.<pid>.tmp' and
renamed, and the directory is synced after the rename as well as the file before it, by fanctl.py's
write_json() and by response.py's _write_json(); a failed write leaves no temporary; and the controller,
when it starts, removes the temporaries whose process is gone and nothing else - not one a running
process may still rename, not the state files, not history.py's own temporaries.

Nothing here runs on a firewall or writes anywhere but a directory of its own that it removes. The
syncs are counted by a stand-in for os.fsync that still syncs.

    python3 tools/test-state-files.py"""

import inspect
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'src' / 'opnsense' / 'scripts' / 'fanctl'

for missing in ('fcntl', 'syslog'):
    try:
        __import__(missing)
    except ImportError:
        stub = types.ModuleType(missing)
        for name in ('LOG_NOTICE', 'LOG_WARNING', 'LOG_ERR', 'LOG_CRIT', 'LOG_INFO', 'LOG_PID',
                     'LOG_DAEMON', 'LOCK_EX', 'LOCK_NB', 'LOCK_UN'):
            setattr(stub, name, 0)
        sys.modules[missing] = stub

sys.path.insert(0, str(SCRIPTS))
import fanctl                                   # noqa: E402
import response                                 # noqa: E402

failures = []


def check(label, condition, shown=''):
    print('%s  %s%s' % ('ok  ' if condition else 'FAIL', label, ('  [%s]' % (shown,)) if shown else ''))
    if not condition:
        failures.append(label)


def gone_pid():
    """The pid of a process that has ended: one started here and waited for."""
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    return child.pid


real_fsync = os.fsync
synced = []


def counting_fsync(descriptor):
    synced.append('directory' if stat.S_ISDIR(os.fstat(descriptor).st_mode) else 'file')
    return real_fsync(descriptor)


scratch = tempfile.mkdtemp(prefix='fanctl-state-')
sleeper = None
try:
    # -- fanctl.py's write_json: the file and then the directory ----------------------------------
    fanctl.ensure_dirs = lambda: None        # the real one makes /var/run/fanctl and the others
    target = os.path.join(scratch, 'status.json')
    os.fsync = counting_fsync
    try:
        fanctl.write_json(target, {'status': 'ok'})
    finally:
        os.fsync = real_fsync
    check('write_json writes the file', fanctl.read_json(target) == {'status': 'ok'})
    check('write_json syncs the file and then the directory', synced == ['file', 'directory'], synced)
    check('write_json leaves no temporary', sorted(os.listdir(scratch)) == ['status.json'],
          sorted(os.listdir(scratch)))

    # A write that fails takes its temporary away: the target's name is a directory here.
    occupied = os.path.join(scratch, 'held.json')
    os.mkdir(occupied)
    try:
        fanctl.write_json(occupied, {'held': True})
        raised = False
    except OSError:
        raised = True
    check('a write that fails is raised', raised)
    check('a write that fails leaves no temporary',
          not [name for name in os.listdir(scratch) if name.endswith('.tmp')], os.listdir(scratch))
    os.rmdir(occupied)

    check('sync_directory answers True for a directory', fanctl.sync_directory(scratch) is True)
    check('sync_directory answers False, and raises nothing, for one that is not there',
          fanctl.sync_directory(os.path.join(scratch, 'not-there')) is False)

    # -- response.py's _write_json: the same --------------------------------------------------------
    measured = os.path.join(scratch, 'measured.json')
    synced.clear()
    os.fsync = counting_fsync
    try:
        response._write_json(measured, {'channels': {}})
    finally:
        os.fsync = real_fsync
    check('response.py syncs the file and then the directory', synced == ['file', 'directory'], synced)
    check('response.py leaves no temporary',
          not [name for name in os.listdir(scratch) if name.endswith('.tmp')], os.listdir(scratch))
    occupied = os.path.join(scratch, 'deadman.json')
    os.mkdir(occupied)
    try:
        response._write_json(occupied, {})
        raised = False
    except OSError:
        raised = True
    check('response.py: a write that fails is raised and leaves no temporary',
          raised and not [name for name in os.listdir(scratch) if name.endswith('.tmp')],
          os.listdir(scratch))
    os.rmdir(occupied)

    # -- The controller's start: the temporaries whose process is gone, and nothing else -------------
    state = os.path.join(scratch, 'state')
    os.mkdir(state)
    dead = gone_pid()
    sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    stale = ['status.json.%d.tmp' % dead, 'measured.json.%d.tmp' % dead,
             'board-curve.json.%d.tmp' % dead, 'deadman.json.%d.tmp' % dead]
    kept = ['status.json', 'baseline.json', 'held.json',
            'status.json.%d.tmp' % os.getpid(),             # this process's own
            'status.json.%d.tmp' % sleeper.pid,             # a running process may still rename it
            '.tmp-k2x9q1', 'live.json',                     # history.py's temporary and its file
            'status.json.tmp', 'notes.%d.tmp' % dead]       # another form
    for name in stale + kept:
        with open(os.path.join(state, name), 'w') as handle:
            handle.write('{}\n')
    synced.clear()
    os.fsync = counting_fsync
    try:
        removed = fanctl.remove_stale_temporaries(state)
    finally:
        os.fsync = real_fsync
    check('the temporaries whose process is gone are removed and named', sorted(removed) == sorted(stale),
          removed)
    check('everything else is left', sorted(os.listdir(state)) == sorted(kept), sorted(os.listdir(state)))
    check('the directory is synced after the removal', synced == ['directory'], synced)
    check('a second start finds nothing to remove', fanctl.remove_stale_temporaries(state) == [])
    check('a directory that is not there removes nothing and raises nothing',
          fanctl.remove_stale_temporaries(os.path.join(scratch, 'not-there')) == [])

    # The daemon removes them when it starts: after the settings say it runs, before it restores a run
    # that was killed and before the first state file it writes (the baseline, the status, the hold).
    source = inspect.getsource(fanctl.daemon)
    start = source.find('remove_stale_temporaries()')
    first_write = min(source.find(call) for call in ('capture_baseline(', 'write_status(', 'mark_held('))
    check('the daemon removes them when it starts, before its first write',
          0 < source.find("'not starting: fan control is turned off") < start < source.find('read_json(HELD)')
          < first_write, start)
finally:
    os.fsync = real_fsync
    if sleeper is not None:
        sleeper.kill()
        sleeper.wait()
    shutil.rmtree(scratch, ignore_errors=True)

print()
print('%d failed' % len(failures) if failures else 'all passed')
sys.exit(1 if failures else 0)
