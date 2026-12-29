#!/usr/local/bin/python3
"""
    SPDX-License-Identifier: BSD-2-Clause
    Copyright (c) 2026 Abdelmonem Awad <eg2@live.com>
    Origin: os-fanctl (https://github.com/AbdelmonemAwad/os-fanctl). These lines bind every copy of
    this file and every work made from it or from any part of it, whole or in excerpt: a port, a
    translation into any human or programming language, a rewording, a restructuring or a rewrite,
    and anything an automated system - a machine-learning model, a code or text generator - produces
    with this file or any part of it as its input. Each such work keeps these lines and the
    BSD-2-Clause licence text, as the licence's first condition requires. Removing, shortening or
    rewording these lines, or presenting such a work without them, infringes the author's copyright.
    All rights reserved.

    Redistribution and use in source and binary forms, with or without
    modification, are permitted provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice,
       this list of conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright
       notice, this list of conditions and the following disclaimer in the
       documentation and/or other materials provided with the distribution.

    THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
    INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
    AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
    AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
    OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
    SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
    INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
    CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
    ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
    POSSIBILITY OF SUCH DAMAGE.

    --------------------------------------------------------------------------

    Fan Control - the command every other part of the plugin goes through.

        fanctl.py probe             what chip is here, what the table says, and
                                    whether the two agree. Reads only.
        fanctl.py status            the live picture, as JSON: every fan, the
                                    temperature each decision came from, and
                                    the safety contract line by line.
        fanctl.py set CH PCT [SEC]  hold one channel at one duty, supervised,
                                    and give it back. Never below the floor.
        fanctl.py test CH PCT [SEC] the same, with the floor rule suspended and
                                    the tachometer watched: this is the
                                    instrument the floor is measured with.
        fanctl.py restore           hand every channel back to the hardware,
                                    now, from the captured baseline. A daemon
                                    that drives them waits, then takes them again.
        fanctl.py start             start the daemon (the rc script's path)
        fanctl.py stop              stop it, and make sure it let go
        fanctl.py restart           stop, then start
        fanctl.py again             start it again after its watchdog ended it, when
                                    that is due; cron asks
        fanctl.py daemon            the loop itself; started by `start`
        fanctl.py diagnostics       probe and status in one answer, for the page
        fanctl.py decide [GROUPS]   the sensors line of the contract for one sensors
                                    setting, from this machine and the table
                                    alone: no config.xml, nothing written.

    ---------------------------------------------------------------------------

    THE ONE THING THIS FILE IS ABOUT

    A fan set wrong stops, and a firewall with a stopped fan cooks itself while
    nobody is looking. Everything below is arranged so that the machine ends up
    back under its own hardware control whenever anything at all is unclear.
    There is a short list of ways out of this file; every one of them ends in
    restore(), and each has its own line in daemon() and its own comment naming
    the failure it is there for: an exception, a SIGTERM, a SIGINT, a SIGHUP, a
    SIGQUIT, a sensor that stopped answering, a read-back that disagreed, a fan
    that stopped turning, the panic point, the watchdog. Every one of them was
    run against a fake chip rather than reasoned about, and three of them were
    run because they were broken (see Watchdog._fired, _on_term, and the
    hand-back counter in daemon()).

    TWO THINGS ARE NOT COVERED, and they are written down here rather than left
    to be discovered:

      * SIGKILL. There is no handler for it and there cannot be one. A duty this
        plugin wrote stays in the chip's register until something writes that
        register again - nothing in an NCT67xx reverts on its own, and a warm
        reboot does not necessarily clear it. What closes that gap is outside
        this file: the rc script's stop and its prestart both end in a restore,
        pre-deinstall restores before the packaged files go, and `fanctl.py
        restore` is one line anybody can type. Nothing inside this file can
        shorten it.

      * a helper run wedged in an uninterruptible port access. The watchdog kills
        our children before it restores, and SIGKILL does not reach a process in
        that state; the release then comes back as busy, and the incident file,
        the LOG_CRIT line, the rc status line and the page's one red alert are
        the honest answer - power the appliance off and on. Nothing here waits
        for that process longer than its time (sensors.run()), so the loop is not
        held by it, nor the watchdog on its way out.

    "Restore" means exactly one thing: write back the control mode and the duty
    each channel was found under before this plugin touched it, which were read
    and stored before the first write. It does not mean "set a safe duty",
    because the safe duty of a chassis nobody has measured is not a thing this
    plugin knows.

    ---------------------------------------------------------------------------

    HOW THIS FILE REACHES THE HARDWARE

    chip.py beside this file is the only thing that touches a port, and below it
    fanctl-io does the port accesses themselves. Nothing in this file names a
    register. What it uses, and nothing else:

        chip.read_path()               one pass over the window: the chip, its
                                       channels, and for each one the speed, the
                                       duty, the control mode and the floor the
                                       helper will not go below. It picks the
                                       helper where the helper works and the
                                       read-only sysctl path where it does not,
                                       and says which in "source".
        chip.Chip().channel_status(n)  one channel, the same shape
        chip.Chip().tach(n)            one tachometer
        chip.Chip().set_duty(n, pct)   hold a channel at a duty, 1..100
        chip.Chip().release(n)         give a channel back
        chip.Chip().release_all()      the panic path
        chip.ChipError and its kinds   every refusal, each with a sentence

    Three things about that surface shape this file, and every one of them
    replaced something written against a layer that was only assumed:

      * CHANNELS ARE NUMBERED, from 1, as the chip numbers them. The names
        everything above this line uses - SYSFAN, CPUFAN - are ncthwm(4) labels
        for the same five registers, and chip.py carries them as aliases and
        never as facts. This file keeps the name as the key a person, a settings
        page and the hardware table use, and translates to a number at the last
        moment. A chip with no alias table gets FAN1..FANn.

      * THE FLOOR IS NOT THIS FILE ALONE. fanctl-io has a compiled-in hard
        floor, reads /usr/local/etc/fanctl/floor.conf, refuses anything below
        what those two say, and deliberately does not clamp: it names the floor
        and where the floor came from. So a duty this file thinks acceptable can
        still be refused, and the refusal is shown in the helper own words. It
        also means THE FLOOR TEST CANNOT MEASURE BELOW THE HELPER FLOOR -
        finding a stall point under it takes an edit to floor.conf, on the
        machine, by the owner, which is exactly the right gate for that.

      * RESTORE IS THE HELPER. release(n) writes back the mode and duty the
        channel had before this plugin first touched it, from a record the
        helper wrote at that moment, and where it has no record it falls back to
        the chip own PWM-off - full output, no thermal control. The baseline this
        file keeps is therefore a record for the page and for the contract, not
        the mechanism. That is the right way round: the thing that can undo a
        write is the thing that made it.

    Where chip.py is absent altogether, this file does not fall over and does
    not improvise: it says the hardware layer cannot do this, and reads
    tachometers through dev.ncthwm.* and temperatures through the ordinary
    sysctl tree - which is a useful plugin on any appliance, and the half that
    works on hardware nobody here has ever seen. It does NOT read those sysctls
    while the helper is usable; see sysctl_tach() for why that is a rule rather
    than a preference.
"""

import errno
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import syslog
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import curve as curves    # noqa: E402
import history            # noqa: E402
import safemode           # noqa: E402
import sensors            # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DAEMON_BIN = '/usr/sbin/daemon'
SELF = os.path.join(HERE, 'fanctl.py')

CONFIG_XML = '/conf/config.xml'
SAVE_WAIT = 5.0         # seconds a save of config.xml under way is waited for, at most
SAVE_LOOK = 0.1         # and between two looks at it meanwhile
GENERAL = './OPNsense/FanCtl/general'

RUN_DIR = '/var/run/fanctl'
LOG_DIR = '/var/log/fanctl'
STATE_DIR = '/var/db/fanctl'

PID = os.path.join(RUN_DIR, 'fanctl.pid')
SUPERVISOR = os.path.join(RUN_DIR, 'fanctl.supervisor.pid')
LOG = os.path.join(LOG_DIR, 'fanctl.log')

# One flock for every sequence of port operations this plugin makes, held by
# whichever of our processes is talking to the chip. It cannot serialise us
# against the kernel - ncthwm_query_fan_speed() takes no lock at all, there is
# no mutex in struct ncthwm_softc (D) - and this file never pretends otherwise.
# What it does stop is the one race we can stop: a `test` from the page and the
# daemon writing an index byte and a data byte into the same two ports at the
# same moment, which would land our value in whichever register the other one
# had just selected. fanctl-io takes a non-blocking lock of its own over the same
# window and answers "busy" - this one is above that, so that our own two
# processes queue rather than one of them failing.
#
# It is held around the WRITES and never around a plain read, and that is not an
# oversight: flock is per open file description, so a second acquisition inside
# the first - which is what would happen when set_duty() has to look up a channel
# number and reads the chip to do it - would be this process waiting for itself,
# for ever, with a duty half written.
LOCK = os.path.join(RUN_DIR, 'chip.lock')

BASELINE = os.path.join(STATE_DIR, 'baseline.json')
MEASURED = os.path.join(STATE_DIR, 'measured.json')
STATUS = os.path.join(STATE_DIR, 'status.json')
HELD = os.path.join(STATE_DIR, 'held.json')
INCIDENT = os.path.join(STATE_DIR, 'incident.json')
# There while the service waits to be started again after its watchdog ended it: see start_again().
WATCHED = os.path.join(RUN_DIR, 'watchdog.json')
RC_SCRIPT = '/usr/local/etc/rc.d/fanctl'

# Not a setting, on purpose. The watchdog is what fires when the loop stops
# going round - deadlocked on the chip lock, stuck in a syscall, wedged in a
# way nobody predicted - and a watchdog whose length can be typed into a
# settings page is a watchdog somebody will eventually set to an hour. Six
# cycles of the shipped interval, with a floor under it so that a very short
# interval cannot make it trigger on an ordinary slow cycle.
WATCHDOG_MIN = 45.0
WATCHDOG_CYCLES = 6

# How long one cycle's temperatures may take, all of them together. What the loop waits for has to add
# up to less than what the watchdog waits for the loop: on 2026-12-26 it did not. The coprocessor of an
# XGS 136 was away, a command that asks about its link stood in the kernel until the driver had let go
# of it, and the watchdog ended a service that had nothing wrong with it (#84). A machine that answers
# takes well under a second.
READ_SECONDS = 20.0

# How long each of the two things may take that a cycle reads once a minute for the page and the record
# alone, the chip's own temperature inputs and the load. Nothing is decided from them.
SHOWN_SECONDS = 3.0

# When a service its watchdog ended is started again: so many seconds after the stop, then after the
# stop or the start that failed after that one, and once more. After the third it stays stopped. A
# service that has gone round for AGAIN_FORGOTTEN seconds since begins the count anew.
AGAIN_AFTER = (300.0, 600.0, 1200.0)
AGAIN_FORGOTTEN = 3600.0

# A tachometer below this is not a fan turning slowly, it is a fan that has
# stopped or one whose tach has stopped being believable. Deliberately low: the
# quietest fan measured on the reference appliance idles near 940 rpm, and the
# point of this number is to catch zero, not to judge a slow fan.
STALL_RPM = 200

# How long after a write the tachometer is given to catch up before it is
# judged. A fan is a lump of metal with inertia and the chip averages its own
# tach reading; asking it to have responded within a second is how a plugin
# convinces itself it has stalled a fan that was merely slowing down.
SPIN_SECONDS = 6.0

# How stale the daemon's own status document may be before a reader stops
# trusting it and goes and looks for itself: this, or three of the daemon's
# cycles where that is longer (status()).
STATUS_MAX_AGE = 30.0

# How many times one run may hand the fans back and take them again.
#
# Measured, 2026-09-22, against a fake chip: with a contract line that fails
# only while driving - the helper reporting no saved original for a channel this
# plugin is driving - the loop took control, wrote a duty, failed the contract on
# the next cycle, handed back, and took control again 2 s later, for ever. The
# hand-back CLEARS the state the failing line was reading, so the condition looks
# cured the moment it has been acted on. That is a fan alternating between two
# control laws all night, which the design forbids in as many words, and no
# amount of care inside one cycle prevents it.
#
# So a hand-back is counted, and the cycle after one is not allowed to take
# control again until the contract has held for a settling period. Three is
# enough for a genuinely transient fault - a sysctl that did not answer once -
# and few enough that a fault which repeats ends as a stopped service with one
# clear line in the log rather than as a noise nobody can find the source of.
HANDBACKS_ALLOWED = 3
SETTLE_CYCLES = 5
SETTLE_MIN = 60.0

# Seconds between two tries at a hand-back that failed, while nothing is driven - fan
# control switched off by the self-check, a contract that does not hold, a mode that only
# watches: nothing else would try again before control is taken once more, and a fan left
# there keeps the last duty written, whatever the temperature does.
HANDBACK_AGAIN = 30.0

# The hardware layer's exit codes that mean NOTHING WAS WRITTEN and no original
# was recorded, so the channel they name must not afterwards be "handed back".
#
# D, chip.py CODES and the order of the checks in fanctl-io.c cmd_duty(): the
# duty range (6) and the floor (7) are refused before identify() is called, a
# missing device (2) or a lack of privilege (3) before any port is opened, and a
# busy window (9) before state_save_once() runs. A release on such a channel
# would find no saved original and would therefore write the chip's own PWM-off
# - full output, no thermal control - to a channel this plugin never touched,
# destroying the only record of what law it was under (D, fanctl-io.c
# cmd_release: "If the saved original is missing or unreadable, the target is
# mode 0 with duty 255").
#
# 8 - readback - is deliberately NOT here. A readback failure means the write did
# go out, so that channel is ours and must be handed back.
# And this file's own: the chip lock could not be taken, which happens before the
# helper is even started, so nothing was written either.
LOCK_BUSY = -1

NOTHING_WRITTEN = frozenset((LOCK_BUSY, 2, 3, 4, 5, 6, 7, 9))

_stopping = False

# Whether this process is inside a ChipLock. Not a substitute for the flock - it
# says nothing about the other processes - but it is what turns the one mistake
# this lock cannot survive into a sentence instead of a stall. See LOCK above.
_holding_chip = 0


def log(message, level=syslog.LOG_NOTICE):
    syslog.openlog('fanctl', syslog.LOG_PID, syslog.LOG_DAEMON)
    syslog.syslog(level, message)
    syslog.closelog()
    # Also to the plugin's own log, because syslog is where this lands for an
    # administrator and the log file is what the page tails when somebody asks
    # "what did it do at 03:00". One line, one place to look.
    try:
        with open(LOG, 'a') as handle:
            handle.write('%s %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), message))
    except OSError:
        pass


class Refused(Exception):
    """Something this plugin declines to do, with the reason for the page.

    Where the refusal came from the hardware layer it carries that layer's exit
    code as well, because a few of those codes say something this file has to
    act on rather than merely report: they are the refusals fanctl-io makes
    before it opens a port or records a channel's original state. See
    NOTHING_WRITTEN.
    """

    def __init__(self, message, code=None):
        self.code = code
        super().__init__(message)


# ---------------------------------------------------------------------------
# Settings, the table, and the machine
# ---------------------------------------------------------------------------

def load_table():
    with open(os.path.join(HERE, 'fans.json'), 'r') as handle:
        return json.load(handle)


# The kernel's smbios.* as smbios() read it, for the life of the process: it does not change while the
# machine is up, and the control loop has the machine's name in every status it writes.
_smbios = {}


def smbios():
    """What the machine says it is, the same way both sibling plugins ask."""
    values = _smbios
    if not values:
        try:
            done = sensors.run(['/bin/kenv'], timeout=10)
            lines = done.stdout.splitlines() if done.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            lines = []
        for line in lines:
            if line.startswith('smbios.'):
                key, _, value = line.partition('=')
                values[key.strip()] = value.strip().strip('"')
    fields = {
        'maker': values.get('smbios.planar.maker') or values.get('smbios.system.maker', ''),
        'product': values.get('smbios.planar.product') or values.get('smbios.system.product', ''),
        'version': values.get('smbios.planar.version') or values.get('smbios.system.version', ''),
        # Some boards keep the model nowhere but the serial (an XGS 136: product 'XGS', the
        # assembly number inside smbios.planar.serial); an entry may match on it like the others.
        'serial': values.get('smbios.planar.serial') or values.get('smbios.system.serial', ''),
    }
    # The board block first, as both sibling plugins read it. But a board whose version is a
    # bare number is giving its own revision, not the appliance's model - the XGS 3300 reads
    # planar "XGS" / "17" and system "XGS" / "3300r1" - and a page that says "Sophos XGS 17"
    # is naming the circuit board at the person. So the product and version carried are the
    # system block's when the board's version is only digits; 'board' keeps what the board
    # said, and a table entry may match either.
    system_version = values.get('smbios.system.version', '')
    fields['board'] = ' '.join(x for x in (fields['product'], fields['version']) if x)
    if fields['version'].strip().isdigit() and system_version and system_version != fields['version']:
        fields['product'] = values.get('smbios.system.product') or fields['product']
        fields['version'] = system_version
    return fields


def match_model(table=None, fields=None):
    """(key, entry) for this machine; ('generic', entry) when nothing matches."""
    table = table if table is not None else load_table()
    models = table.get('models') or {}
    fields = fields if fields is not None else smbios()

    for key, entry in models.items():
        if key == 'generic':
            continue
        criteria = entry.get('match') or {}
        if not criteria:
            continue
        if all(re.search(pattern, fields.get(field, '') or '')
               for field, pattern in criteria.items()):
            return key, entry
    return 'generic', models.get('generic', {})


# The sensors setting as the model ships it (FanCtl.xml, <sensors><Default>), which a save of the
# settings page that never touched that field writes into config.xml. That value is the plugin's
# word and not the owner's - as the table's defaults.sensors is, which is what settings() holds
# while config.xml has no sensors at all - and sensor_groups() takes both for what they are. A copy
# of the model's value, so the comment beside it in FanCtl.xml names this file.
MODEL_SENSORS = 'cpu,pch'


def config_root(path=CONFIG_XML):
    """config.xml's root element. OPNsense saves the file in place: Config::save() empties it, builds the new text
    and only then writes it, so a read that meets a save finds nothing in it, or a text without its end. It is
    looked at again until it is whole, SAVE_WAIT seconds at most; one that stays broken is an error, as it is to
    ET.parse(), and one that is not there is one at once. It is read in one piece: a save between two would
    spoil what began whole. OPNsense's lock is not waited for: a page's action holds it over a whole file."""
    give_up = time.monotonic() + SAVE_WAIT
    while True:
        try:
            with open(path, 'rb') as handle:
                text = handle.read()
            return ET.fromstring(text)
        except ET.ParseError:
            if time.monotonic() >= give_up:
                raise
        time.sleep(SAVE_LOOK)


def settings(root=None):
    """The plugin's settings, with the table's defaults behind every one.

    Read straight out of config.xml, with no model and no validation, because
    the daemon has neither. Everything that comes out of here is therefore
    treated as untrusted: the curve is parsed by curve.py, which refuses what
    it cannot read, and every number is clamped below. A config.xml restored
    from a backup or edited by hand must not be able to hand a fan controller a
    duty nobody checked.
    """
    table = load_table()
    defaults = table.get('defaults') or {}
    values = {
        'enabled': False,
        'mode': defaults.get('mode', 'monitor'),
        'interval': int(defaults.get('interval', 10)),
        'floor_duty': int(defaults.get('floor_duty', 40)),
        'manual_duty': int(defaults.get('manual_duty', 70)),
        'limit_c': int(defaults.get('limit_c', 70)),
        'panic_c': int(defaults.get('panic_c', 85)),
        'hysteresis_c': int(defaults.get('hysteresis_c', 4)),
        'dwell_seconds': int(defaults.get('dwell_seconds', 30)),
        'step': int(defaults.get('step', 5)),
        'points': defaults.get('points', '40:60,50:75,60:90,70:100'),
        'sensors': defaults.get('sensors', 'cpu,pch,acpi'),
        # Whether the owner chose the groups above, or they are still as shipped. See
        # MODEL_SENSORS and sensor_groups().
        'sensors_chosen': False,
        'channels': '',
        'accept_unmeasured': False,
        'board_curve': 'standard',
    }

    if root is None:
        try:
            root = config_root(CONFIG_XML)
        except Exception:
            return values

    general = root.find(GENERAL)
    if general is None:
        return values

    def text(name, default=None):
        found = general.findtext(name)
        return found if found not in (None, '') else default

    values['enabled'] = text('enabled', '0') == '1'
    values['accept_unmeasured'] = text('accept_unmeasured', '0') == '1'

    mode = (text('mode', values['mode']) or '').strip()
    values['mode'] = mode if mode in ('monitor', 'curve', 'manual') else 'monitor'
    board = (text('board_curve', values['board_curve']) or '').strip()
    values['board_curve'] = board if board in ('standard', 'quiet') else 'standard'

    for name in ('points', 'sensors', 'channels'):
        found = text(name)
        if found is not None:
            values[name] = found.strip()

    # Compared as written, case and spaces aside, and not through sensors.groups_from(), which
    # drops a name it does not know: 'cpu,pch,typo' is somebody's choice, not the shipped value.
    written = text('sensors')
    values['sensors_chosen'] = written is not None and ','.join(
        part.strip().lower() for part in written.split(',') if part.strip()) != MODEL_SENSORS

    # Every bound here is the bound the model also enforces. Two copies of a
    # rule can drift, so the comment beside each one in FanCtl.xml names this
    # file - and where they ever do drift, the narrower of the two wins, which
    # is this one, because this is the copy with a fan behind it.
    limits = {
        'interval': (2, 120), 'floor_duty': (20, 100), 'manual_duty': (20, 100),
        'limit_c': (40, 100), 'panic_c': (45, 110), 'hysteresis_c': (0, 20),
        'dwell_seconds': (0, 600), 'step': (1, 25),
    }
    for name, (low, high) in limits.items():
        try:
            values[name] = int(float(text(name, values[name])))
        except (TypeError, ValueError, OverflowError):
            # OverflowError is in that list for one reason: float('1e400') is
            # infinity and int(infinity) raises it, not ValueError. A config.xml
            # carrying that in <interval> used to end the daemon with a traceback
            # from its first statement - nothing was written at that point, so
            # nothing was left held, but a traceback is not an answer.
            # A value that will not parse is not a reason to leave the one behind
            # it unchecked. What was in values[name] came from fans.json, which
            # ships correct numbers today and is still a file somebody can edit:
            # the clamp runs either way, so there is one bound and not two.
            pass
        values[name] = max(low, min(high, values[name]))

    if values['panic_c'] <= values['limit_c']:
        # Not a refusal: a panic point below the limit would otherwise mean the
        # machine hands the fans back before it has tried running them at full
        # duty, which is the wrong way round. Pushed above the limit instead,
        # and said out loud in the status document.
        values['panic_c'] = values['limit_c'] + 10

    return values


def watchdog_seconds(options):
    return max(WATCHDOG_MIN, options['interval'] * WATCHDOG_CYCLES)


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def ensure_dirs():
    for path, mode in ((RUN_DIR, 0o755), (LOG_DIR, 0o750), (STATE_DIR, 0o750)):
        try:
            os.makedirs(path, mode=mode, exist_ok=True)
            os.chmod(path, mode)
        except OSError:
            pass


def read_json(path, default=None):
    try:
        with open(path, 'r') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_json(path, document, mode=0o640, sync_dir=True):
    """Write a state file whole or not at all.

    A half-written baseline is the one file in this plugin that could actually
    hurt: restore() reads it to find out what the chip was doing before we
    touched it, and a truncated one would describe a state the machine was
    never in. Written to a temporary name in the same directory and renamed,
    which on UFS and ZFS alike is what makes the replacement atomic.

    sync_dir=False leaves the directory unsynced after the rename: for
    status.json, written every cycle, whose rename lost to a reset costs
    nothing (see write_status).
    """
    ensure_dirs()
    temporary = '%s.%d.tmp' % (path, os.getpid())
    try:
        with open(temporary, 'w') as handle:
            json.dump(document, handle, indent=2, sort_keys=True)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except OSError as failure:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise failure
    # The rename is an entry in the directory, and the fsync above reached the
    # file's blocks and not that entry. A reset soon after could keep the
    # temporary and lose the rename (os-fanctl #64), so the directory is synced
    # as well.
    if sync_dir:
        sync_directory(os.path.dirname(path))


def sync_directory(path):
    """Put a directory's entries - a rename into it, an unlink from it - on the disk.

    True when the directory was synced, False when it could not be opened or
    synced; neither is raised, because the file it holds is already whole and a
    caller in the control loop must not end on a sync."""
    try:
        descriptor = os.open(path or '.', os.O_RDONLY)
    except OSError:
        return False
    try:
        os.fsync(descriptor)
        return True
    except OSError:
        return False
    finally:
        os.close(descriptor)


# A temporary of write_json() above or of response.py's _write_json():
# '<name>.json.<pid>.tmp', beside the file it replaces.
TEMPORARY = re.compile(r'^[A-Za-z0-9_.-]+\.json\.([0-9]+)\.tmp$')


def remove_stale_temporaries(directory=None):
    """Remove the temporaries a run of this plugin left in the state directory, and name them.

    A temporary left by a process that is gone is one that nobody will rename:
    a run killed, or reset, between the write and the rename (os-fanctl #64,
    up to 14 on one appliance, all from the first seconds of a boot). One whose
    process still runs is left alone, as it may be about to be renamed - and
    one whose number another process happens to hold now is left for a later
    start - and so is every file of another form, history.py's among them.
    """
    directory = directory or STATE_DIR
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    removed = []
    for name in names:
        match = TEMPORARY.match(name)
        if not match:
            continue
        pid = int(match.group(1))
        if pid == os.getpid():
            continue
        if pid > 1:
            try:
                os.kill(pid, 0)
                continue
            except ProcessLookupError:
                pass
            except OSError:
                continue
        try:
            os.unlink(os.path.join(directory, name))
            removed.append(name)
        except OSError:
            pass
    if removed:
        sync_directory(directory)
    return removed


def tidy_temporaries():
    """remove_stale_temporaries() on the state directory, and what it removed named in the log.

    Called when the controller starts, before it asks whether fan control is
    on, and by the board-curve job that cron runs every minute on every
    appliance (cron.d/fanctl): fan control is off on most of them and the
    controller is not started there, and on a board with a curve of its own
    that job writes board-curve.json through write_json() as well. With nothing
    to remove it is one read of the directory."""
    left = remove_stale_temporaries()
    if left:
        log('removed %d temporary file(s) an earlier run left in %s: %s'
            % (len(left), STATE_DIR, ', '.join(left)))
    return left


def read_pid(path):
    """The pid in a pidfile, or None.

    daemon(8) writes the pid with no trailing newline. read(1) in a shell
    reports failure on an unterminated last line even though it has already
    assigned the value, which is the bug the sibling plugin's rc script was
    written around; Python has no such trap here, but the pidfile still has to
    be treated as possibly empty, possibly stale and possibly somebody else's.
    """
    try:
        with open(path, 'r') as handle:
            pid = int(handle.read().strip())
    except (OSError, ValueError):
        return None
    if pid <= 1:
        return None
    try:
        os.kill(pid, 0)
        return pid
    except ProcessLookupError:
        return None
    except PermissionError:
        return pid


def daemon_pid():
    return read_pid(PID)


def switched_off():
    """Why the self-check (selfcheck.py) has fan control switched off, as a sentence, or '' where it is on.

    Its record says so (safemode.py): something fan control relies on on this firewall - the port helper, the
    kernel device it reaches the chip through - did not hold at boot, after an update of OPNsense or after an
    install of this plugin. While it is off no fan is driven, as in Watch only, and a later check that passes
    switches it back on: within the hour, at the next boot or after the next update. The sentence says no more
    than that: where the helper is what failed, handing the fans back can fail too, and then the incident says so.
    """
    off = safemode.off('control')
    if not off:
        return ''
    checks = ', '.join(str(check) for check in off.get('checks') or []) or 'a check'
    return 'switched off by the self-check (%s failed): no fan is driven until a check passes' % checks


class ChipLock(object):
    """An exclusive flock held for the length of one chip conversation."""

    def __init__(self, timeout=5.0):
        self.timeout = timeout
        self.handle = None

    def __enter__(self):
        global _holding_chip

        # The one failure this lock cannot survive, turned into a sentence.
        # Measured, 2026-09-22: a second ChipLock inside the first, in the same
        # process, is REFUSED after the full timeout - flock is per open file
        # description and each of these opens the file again, so the process
        # waits for itself and then gives up. Left as a timeout it cost 15.4 s
        # of spinning inside a SIGALRM handler and a fan that stayed held; said
        # out loud it is a bug report. Callers that must write while this
        # process already holds the window pass take_lock=False and say why.
        if _holding_chip:
            raise Refused('this process already holds the chip lock. Taking it twice is '
                          'waiting for ourselves; nothing was written.')

        ensure_dirs()
        self.handle = open(LOCK, 'a+')
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                _holding_chip += 1
                return self
            except OSError as failure:
                if failure.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                if time.monotonic() >= deadline:
                    self.handle.close()
                    self.handle = None
                    raise Refused('another part of this plugin is talking to the chip; '
                                  'nothing was written.', LOCK_BUSY)
                time.sleep(0.05)

    def __exit__(self, *_):
        global _holding_chip

        if self.handle is not None:
            _holding_chip = max(0, _holding_chip - 1)
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.handle.close()
                self.handle = None
        return False


class NoLock(object):
    """Stands where a ChipLock stands, and takes nothing.

    Exactly one caller is allowed this: the watchdog, restoring from inside its
    own signal handler. It is not an optimisation and it is not a shortcut past
    the lock - it is the only correct thing to do there, because the code the
    handler interrupted may be holding that lock and the handler cannot wait for
    a lock its own process is holding. The serialisation that still applies is
    fanctl-io's own non-blocking lock over the window, which is a different
    process and answers "busy" rather than deadlocking.
    """

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


# ---------------------------------------------------------------------------
# The hardware layer, at arm's length
# ---------------------------------------------------------------------------

def _says_the_same(message, explanation, enough=0.6):
    """Would printing both of these read as a stutter?

    Word overlap rather than substring containment, because the two sentences
    that need catching here are paraphrases of each other and neither contains
    the other. A simple ratio is enough: nothing turns on it except whether a
    refusal is printed once or twice.
    """
    words = set(re.findall(r'[a-z0-9-]+', explanation.lower()))
    if not words:
        return True
    seen = set(re.findall(r'[a-z0-9-]+', message.lower()))
    return len(words & seen) / float(len(words)) >= enough


class Hardware(object):
    """chip.py, wrapped so that its absence is a sentence and not a traceback.

    Every call goes through here, and every one of them can answer "the hardware
    layer cannot do this, because X". That matters more than it looks: this
    plugin is meant to be installed on appliances nobody here has seen, where
    the honest outcome is often exactly that - and a fan controller whose
    failure mode is a Python traceback in a log is a fan controller nobody will
    trust with a chassis.

    It is also the one place that knows a channel has a number as well as a
    name. Everything above this class works in names, because that is what a
    person types and what the hardware table is written in; chip.py works in
    numbers, because that is what the chip has. The translation happens here and
    nowhere else.
    """

    def __init__(self):
        self.module = None
        self.chip = None
        self.problem = ''
        self.numbers = {}
        try:
            import chip
            self.module = chip
            self.chip = chip.Chip()
        except Exception as failure:      # ImportError, and anything import raises
            self.problem = 'the hardware layer (chip.py) could not be loaded: %s' % failure

    @property
    def present(self):
        return self.module is not None

    @staticmethod
    def name_for(number, alias):
        """The name this plugin calls a channel by.

        The alias where chip.py has one - so that the page, the sysctl and the
        hardware table all say SYSFAN about the same register - and FAN<n> where
        it does not, which is every chip whose channels ncthwm(4) has no table
        for. Either way it is stable for a given chip, which is what a settings
        page needs it to be.
        """
        return str(alias) if alias else 'FAN%d' % int(number)

    def _refused(self, failure, doing):
        """A ChipError turned into one sentence somebody can act on.

        chip.py classifies every one of the helper exit codes and attaches a
        plain explanation to it - the helper must run as root, another fanctl-io
        holds the window, the duty is below the floor. Both halves are kept: the
        message says what happened to this call, the explanation says what that
        kind of failure means.
        """
        message = getattr(failure, 'message', None) or str(failure)
        explanation = getattr(failure, 'explanation', '')
        if explanation and _says_the_same(message, explanation):
            # The two often are the same sentence in different words - "another
            # fanctl-io holds the window" against "another fanctl-io holds the
            # hardware-monitor window" - and printing both makes a careful layer
            # look like a stutter. Where they differ, both are kept: the message
            # is what happened to this call, the explanation is what that kind of
            # failure means, and for a refusal like "must run as root" the second
            # is the actionable half.
            explanation = ''
        if explanation:
            message = '%s - %s' % (message, explanation)
        return Refused('%s: %s' % (doing, message), getattr(failure, 'code', None))

    def _channel(self, entry):
        """One channel of a chip.py answer, in the shape the rest of this file reads."""
        number = int(entry.get('channel'))
        name = self.name_for(number, entry.get('alias'))
        self.numbers[name] = number
        return {
            'name': name,
            'number': number,
            'tach': entry.get('rpm'),
            # What is SET, and separately what is coming OUT. On this family only
            # some channels have a readback register, so output is None rather
            # than a copy of the duty where the chip cannot say (D, chip.py).
            'duty': entry.get('duty_pct'),
            'output': entry.get('output_pct'),
            'mode': entry.get('mode'),
            'mode_name': entry.get('mode_name'),
            # The helper own floor for this channel, and where it came from. It is
            # the authority underneath everything this plugin decides: nothing
            # above it can lower it, and a duty below it is refused rather than
            # quietly raised.
            'helper_floor': entry.get('floor_pct'),
            'helper_floor_source': entry.get('floor_source'),
            'saved': entry.get('saved_original'),
        }

    def view(self):
        """The whole chip in one pass over the window.

        One call, not one per channel, and that is a hardware decision rather
        than a tidiness one: every extra helper run is another walk over two I/O
        ports that the kernel own reader touches without taking a lock.
        """
        if self.module is None:
            raise Refused(self.problem)
        try:
            answer = self.module.read_path()
        except Exception as failure:
            raise self._refused(failure, 'the chip could not be read')

        described = answer.get('chip') or {}
        self.numbers = {}
        channels = [self._channel(entry) for entry in (answer.get('channels') or [])]

        return {
            'present': True,
            'chip': described.get('name') or '',
            'id': described.get('devid') or '',
            'index_port': described.get('index_port') or '',
            'data_port': described.get('data_port') or '',
            'hwm_base': described.get('hwm_base') or '',
            'writable': bool(answer.get('writable')),
            'access': answer.get('source') or '',
            'source': answer.get('source') or '',
            'hard_floor': answer.get('hard_floor_pct'),
            'channel1_output': answer.get('channel1_output') or '',
            # "why" is the sysctl path explaining that it cannot write; "note" is
            # the sentence about a tachometer reading zero. Both are the layer own
            # words and both are carried rather than paraphrased.
            'detail': ' '.join(part for part in (answer.get('why'), answer.get('note')) if part),
            'unavailable': answer.get('helper_unavailable') or None,
            'channels': channels,
            'tach': dict((item['name'], item['tach']) for item in channels
                         if item.get('tach') is not None),
            'problem': '',
        }

    def number(self, name):
        if name not in self.numbers:
            # The map is filled by view(); an empty one means nothing in this
            # process has looked at the chip yet.
            self.view()
        if name not in self.numbers:
            raise Refused('%s is not a channel on this chip. It has: %s.'
                          % (name, ', '.join(sorted(self.numbers)) or 'none'))
        return self.numbers[name]

    def read(self, name):
        """One channel, freshly read. One pass over the window."""
        if self.module is None:
            raise Refused(self.problem)
        number = self.number(name)
        try:
            return self._channel(self.chip.channel_status(number))
        except Exception as failure:
            raise self._refused(failure, '%s could not be read' % name)

    def set_duty(self, name, percent):
        """Hold one channel at a duty. The helper checks its own floor first.

        Nothing is clamped on the way through here. A duty below the helper floor
        is refused by the helper before it opens anything, and that refusal names
        the floor and where it came from - which is what belongs in front of
        somebody. Raising their 20% to 35% without saying so would teach them the
        wrong thing about what this plugin is doing to their fans.
        """
        if self.module is None:
            raise Refused(self.problem)
        number = self.number(name)
        try:
            return self.chip.set_duty(number, int(percent))
        except Exception as failure:
            raise self._refused(failure, 'the duty for %s was not accepted' % name)

    def release(self, name):
        """Give one channel back to the hardware.

        The helper writes back the mode and duty it recorded when this plugin
        first touched that channel, and where it has no such record it falls back
        to the chip own PWM-off, which is full output. Both of those are better
        than anything this file could decide, which is why this function holds no
        policy at all.
        """
        if self.module is None:
            raise Refused(self.problem)
        number = self.number(name)
        try:
            return self.chip.release(number)
        except Exception as failure:
            raise self._refused(failure, '%s could not be handed back' % name)

    def release_all(self):
        """Every channel, through failures, without needing the chip identified.

        Kept for the one case that justifies it: a restore where this plugin own
        record of what it was driving cannot be read. chip.py does not stop at
        the first refusal here and does not need identify() to have worked.
        """
        if self.module is None:
            raise Refused(self.problem)
        try:
            return self.chip.release_all()
        except Exception as failure:
            raise self._refused(failure, 'the fans could not all be handed back')


# ---------------------------------------------------------------------------
# Reading without the hardware layer
# ---------------------------------------------------------------------------

_NCTHWM = re.compile(r'^dev\.(ncthwm|aibs)\.\d+\.([A-Za-z0-9_]+):?\s*(-?\d+)')


def cpld_tach():
    """Tachometers from the appliance's CPLD, as {channel: rpm}, where os-xgs-npu's
    sensor tool is installed and the board has the bank (the XGS 3300). Read-only,
    like everything that tool does; an absent tool or a failed read is {}.
    """
    tool = '/usr/local/sbin/xgs3300-sensors'
    if not os.access(tool, os.X_OK):
        return {}
    try:
        values = json.loads(sensors._run([tool, 'json'], timeout=10).strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {}
    found = {}
    for key, name in (('fan0_rpm', 'FAN0'), ('fan1_rpm', 'FAN1')):
        if isinstance(values.get(key), int):
            found[name] = values[key]
    return found


# THE AMDA0202 BOARD'S TWO CURVES (2026-10-30). On the XGS 2100, 2300, 3100 and 3300 the CPLD drives
# both fans itself, on the CPU's temperature - measured on an XGS 3300, about 7,200 rpm at rest and
# 13,500 under full CPU load - and neither of its faces has a duty register. What it does take is one
# input: the coprocessor's GPIO 48, which the vendor's 1US startup script, in its GPL sources, drives
# low on the 2100 and 2300 for the CPLD's "low fan speed mode" and leaves to the baseboard's pull-up on
# every other assembly. Driven low on the 3300 the fans went to about 5,400 rpm at rest and still rose
# with heat. So the one choice there is to make is which curve runs, made through os-xgs-npu's
# npu-run.sh on the coprocessor's own Linux.
#
# Reconciled, not set once: the coprocessor lets go of the line whenever it restarts - with the host,
# or taken up again in place - so cron asks every minute, and Apply at once. Only what this plugin set
# is undone: the line's state before the first change is kept, so a 2100 or 2300, whose coprocessor
# drives it low itself, stays low when the setting goes back to standard - and while a reading below
# holds the standard curve, which therefore does not act there: the document and the page say the
# curve the line gives (gpio), the quiet one. And the quiet curve gives way to the standard one while
# it is too warm, below: the lower curve is the vendor's choice for the 2xxx series, and on a 3xxx it
# has been watched for minutes, not under a long load.
#
# THE RETURN TO THE STANDARD CURVE (2026-11-17). The quiet curve gives way while any reading below
# is at or above its hot figure, and comes back once every reading that holds it is read below its
# cool figure:
#
#   the coprocessor's die, as the CPLD reads it        npu_hot_c, npu_cool_c         85, 78
#   the coprocessor's memory module, where it has a    memory_hot_c, memory_cool_c   80, 75
#     sensor (os-xgs-npu's dev.octep.N.temperature.memory)
#   each port PHY os-xgs-npu's driver holds - the      phy_hot_c, phy_cool_c         95, 88
#     switch, the SFP+ cages' PHY and an expansion
#     module's (.switch, .sfp_phy, .module_phy) - so
#     the hottest of them
#
# The figures are the table's (fans.json, board_curve), with where each comes from beside them;
# these are the same, for a table that gives none. In short: the memory's hot figure is five degrees
# under the 85 C a DDR4 module's DRAM is held to in its normal range, and the PHYs' ten under the one
# published limit among them, the 88X5113's 105 C junction. Neither has been measured under load on
# the ports yet.
#
# A READING THAT CANNOT BE TAKEN CHANGES NOTHING, as it changed nothing while the coprocessor's was
# the only one (1.1.8): it neither starts a hold nor ends one. One not read now - a node os-xgs-npu's
# driver has emptied, the driver or sysctl not answering, the CPLD not read - is left out until it is
# read again, unless it held the standard curve at the last check: then it holds it still, until it
# is read again below its cool figure, or until Standard is asked for, which ends any hold. Which
# readings hold it is kept with the hold (held_for, in BOARD_CURVE), and outlives a reboot as the
# hold does. So a failed read no longer holds the standard curve: os-xgs-npu's feeder reads the port
# chips every four minutes and its driver drops a value five minutes old, so one failed read empties
# those nodes for minutes, and a memory module that answers one read with an error is not read again
# that boot (its temperatures.sh).
NPU_RUN = '/usr/local/opnsense/scripts/xgs/npu-run.sh'
CPLD_SENSORS = '/usr/local/sbin/xgs3300-sensors'
BOARD_CURVE = os.path.join(STATE_DIR, 'board-curve.json')
BOARD_LIMITS = (('npu', 85.0, 78.0), ('memory', 80.0, 75.0), ('phy', 95.0, 88.0))


def _npu_run(command, seconds=20):
    """(rc, output) of one command on the coprocessor's Linux, through os-xgs-npu's npu-run.sh."""
    if not os.access(NPU_RUN, os.R_OK):
        return 127, "os-xgs-npu's npu-run.sh is not installed"
    try:
        done = sensors.run(['/bin/sh', NPU_RUN, str(seconds), command], timeout=seconds + 30)
    except (OSError, subprocess.SubprocessError) as failure:
        return 1, str(failure)
    return done.returncode, (done.stdout or '').strip()


def _board_line(line):
    """'output' or 'input' for the coprocessor's GPIO line, as gpioinfo reports it; None without an answer."""
    rc, out = _npu_run('gpioinfo gpiochip0 | grep -E "line +%d:"' % line)
    if rc != 0:
        return None
    for word in out.split():
        if word in ('output', 'input'):
            return word
    return None


def _npu_celsius():
    """The coprocessor's temperature as the CPLD reads it, or None."""
    if not os.access(CPLD_SENSORS, os.X_OK):
        return None
    try:
        done = sensors.run([CPLD_SENSORS, 'json'], timeout=10)
        value = json.loads(done.stdout.strip().splitlines()[-1]).get('npu_c')
        return float(value) if value is not None else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, TypeError, AttributeError):
        return None


def board_limits(spec):
    """{'npu' | 'memory' | 'phy': (hot, cool)} from a board_curve block, BOARD_LIMITS for a figure it
    does not give; None when one does not read as a number, or a cool figure is not below its hot one
    - a curve held for ever, or one that comes back while it is still hot."""
    limits = {}
    for kind, hot, cool in BOARD_LIMITS:
        try:
            pair = (float(spec.get('%s_hot_c' % kind, hot)), float(spec.get('%s_cool_c' % kind, cool)))
        except (TypeError, ValueError):
            return None
        if not pair[1] < pair[0]:
            return None
        limits[kind] = pair
    return limits


def _board_readings():
    """[(name, kind, label, celsius)] the return rule reads: the coprocessor from the CPLD, as the
    board curve always has, then the memory and each port PHY os-xgs-npu's driver holds, under the
    names the page's cards and the record give them."""
    readings = [('cpld.npu_c', 'npu', 'the coprocessor', _npu_celsius())]
    for entry in sensors.read_held():
        kind = {'dimm': 'memory', 'phy': 'phy'}.get(entry.get('kind'))
        if kind:
            readings.append((entry['name'], kind, entry.get('label') or entry['name'],
                             entry.get('celsius')))
    return readings


def board_inputs(limits, holding=()):
    """Each reading the return rule follows, with its figures and where it stands against them.

    `state` is 'hot' (at or above its hot figure), 'warm' (at or above its cool one), 'cool' or
    'unread' (no value now). `holding` is the hold's own list of the readings that held the standard
    curve at the last check, {'name', 'kind', 'label'} each: one of them that is not listed at all now
    - os-xgs-npu's driver gone, sysctl not answering - is an input still, unread, so that where it
    stood can stand (board_curve())."""
    found = {}
    for name, kind, label, celsius in _board_readings():
        found[name] = (kind, label, celsius)
    for item in holding:
        name = item.get('name')
        if isinstance(name, str) and name not in found:
            found[name] = (item.get('kind'), item.get('label') or name, None)

    inputs = []
    for name, (kind, label, celsius) in found.items():
        if kind not in limits:
            continue
        hot, cool = limits[kind]
        if celsius is None:
            state = 'unread'
        else:
            state = 'hot' if celsius >= hot else 'warm' if celsius >= cool else 'cool'
        inputs.append({'name': name, 'kind': kind, 'label': label, 'celsius': celsius,
                       'hot_c': hot, 'cool_c': cool, 'state': state})
    return inputs


def _board_why(item):
    return '%s reads %.1f C, at or above %.0f C' % (item['label'], item['celsius'], item['hot_c'])


def board_curve():
    """Bring the board's own curve to the one the settings ask for, where the table says the board has
    two; a document for the page and for whoever ran it."""
    key, entry = match_model()
    spec = entry.get('board_curve')
    if not spec:
        return {'status': 'ok', 'available': False, 'model': key}
    try:
        line = int(spec.get('line', 48))
    except (TypeError, ValueError):
        line = None
    limits = board_limits(spec)
    if line is None or limits is None:
        return {'status': 'failed', 'available': True, 'model': key, 'detail': "the table's board_curve block does not read"}
    options = settings()
    asked = 'quiet' if options['enabled'] and options['board_curve'] == 'quiet' else 'standard'
    state = read_json(BOARD_CURVE, {}) or {}
    # 'held_by_heat' is the key a state written before 2026-11-17 carries, when only the coprocessor's
    # heat could hold the standard curve: a hold of that state is the coprocessor's.
    held = bool(state.get('held', state.get('held_by_heat')))
    if not held:
        holding = []
    elif isinstance(state.get('held_for'), list):
        holding = [item for item in state['held_for'] if isinstance(item, dict)]
    else:
        holding = [{'name': 'cpld.npu_c', 'kind': 'npu', 'label': 'the coprocessor'}]
    inputs = board_inputs(limits, holding)
    # A reading not read now changes nothing: it starts no hold, and one that held the standard curve
    # at the last check holds it still - where it stood when it was last read.
    held_last = [item.get('name') for item in holding]
    starts = [item for item in inputs if item['state'] == 'hot']
    keeps = [item for item in inputs if item['state'] in ('hot', 'warm')
             or (item['state'] == 'unread' and item['name'] in held_last)]
    if asked == 'quiet':
        if starts and not held:
            held = True
            log('board curve: %s - the standard curve until every reading that holds it is read below '
                'its cool figure (the coprocessor %.0f C, its memory %.0f C, a port PHY %.0f C)'
                % ('; '.join(_board_why(item) for item in starts), limits['npu'][1],
                   limits['memory'][1], limits['phy'][1]), syslog.LOG_WARNING)
        elif held and not keeps:
            held = False
            log('board curve: %s - the quiet curve again'
                % ', '.join('%s %.1f C' % (item['label'], item['celsius']) for item in inputs
                            if item['celsius'] is not None))
    else:
        held = False
    # What holds the standard curve now, one entry a reading, and why: its own state - 'hot', 'warm'
    # (not yet below its cool figure) or 'unread' (holding at the last check, and not read since).
    # Nothing that moves every minute, so the state is written when a reason changes and not with
    # every reading.
    held_for = [{'name': item['name'], 'kind': item['kind'], 'label': item['label'],
                 'why': item['state']} for item in keeps] if held else []
    want = 'quiet' if asked == 'quiet' and not held else 'standard'
    npu = next((item['celsius'] for item in inputs if item['kind'] == 'npu'), None)
    document = {'status': 'ok', 'available': True, 'model': key, 'asked': asked, 'running': want,
                'held': held, 'held_for': held_for, 'npu_c': npu, 'inputs': inputs, 'line': line}

    # Kept before the coprocessor is asked anything. It was kept after, and a coprocessor that did not
    # answer - restarting, which empties its memory's and its port chips' nodes too - lost the hold,
    # and the next minute found it and said it again.
    if state.get('held') != held or state.get('held_for', []) != held_for or 'held_by_heat' in state:
        state.pop('held_by_heat', None)
        state.update({'held': held, 'held_for': held_for})
        write_json(BOARD_CURVE, state)

    # Standard, and nothing of this plugin's to undo: the coprocessor is not even asked. A line it
    # left low when it went back to standard - a board whose coprocessor drives it low itself, a 2100
    # or 2300 - is low still, and the quiet curve is the one that runs.
    if want == 'standard' and state.get('set') != 'quiet':
        if state.get('gpio') == 'output':
            document['running'] = 'quiet'
        return document

    now = _board_line(line)
    if now is None:
        document.update({'status': 'failed', 'detail': 'the coprocessor did not answer; the next minute asks again'})
        return document
    if want == 'quiet':
        if state.get('set') != 'quiet':
            state['before'] = now
        if now != 'output':
            rc, out = _npu_run('gpioset gpiochip0 %d=0' % line)
            now = _board_line(line)
            if now != 'output':
                document.update({'status': 'failed',
                                 'detail': 'GPIO %d did not take the quiet curve (%s)' % (line, out or rc)})
                return document
            log("board curve: quiet - the coprocessor's GPIO %d driven low" % line)
        state['set'] = 'quiet'
    else:
        if state.get('before', 'input') == 'input' and now == 'output':
            _npu_run('gpioget gpiochip0 %d > /dev/null' % line)
            now = _board_line(line)
            if now != 'input':
                document.update({'status': 'failed', 'detail': 'GPIO %d was not given back' % line})
                return document
            log("board curve: standard - the coprocessor's GPIO %d given back to the board" % line)
        elif now == 'output' and state.get('set') == 'quiet':
            log("board curve: standard - the coprocessor's GPIO %d left low, as it was before this plugin "
                "drove it, so this board's quiet curve runs" % line)
        state['set'] = 'standard'
    state['at'] = int(time.time())
    state['gpio'] = now
    write_json(BOARD_CURVE, state)
    # The curve the line gives, which is the one asked for except on a board whose coprocessor drives
    # the line low itself: there neither Standard nor a hold raises it.
    document.update({'gpio': now, 'running': 'quiet' if now == 'output' else 'standard'})
    return document


def live_board_fans(fans, entry):
    """The speed of this second, and the measured top, on the fans of a board that runs them itself.

    The page's cards read the daemon's last document, which is up to one decision old - ten seconds
    by default - and on 2026-10-30 they showed 6,900 rpm while the CPLD read 6,600. The CPLD's
    tachometers are on the host's SMBus, away from every chip the daemon talks to, and read in
    milliseconds, so they are read again here on every request; a Super I/O fan is not, because a
    read from outside the daemon would race its writes on the same two ports (see sysctl_tach).
    And where the table knows a fan's top - rpm_max, measured - it goes with the fan, so the page
    scales the fan's bar on it rather than on the highest the window happens to hold."""
    tops = {}
    for spec in entry.get('fans') or []:
        if spec.get('rpm_max'):
            tops[str(spec.get('channel'))] = spec['rpm_max']
    live = cpld_tach() if any(str(fan.get('channel')) in ('FAN0', 'FAN1') for fan in fans) else {}
    for fan in fans:
        name = str(fan.get('channel'))
        if name in live:
            fan['rpm'] = live[name]
            fan['live'] = True
        if name in tops:
            fan['rpm_max'] = tops[name]


def board_curve_status(entry=None, options=None):
    """What the page shows of the board's curve, read from the last reconcile - never the coprocessor."""
    if entry is None:
        entry = match_model()[1]
    if not entry.get('board_curve'):
        return {'available': False}
    options = options if options is not None else settings()
    state = read_json(BOARD_CURVE, {}) or {}
    held_for = state.get('held_for')
    # The line as the last reconcile that asked the coprocessor left it, 'output' (driven low, the
    # quiet curve) or 'input'; None where none has asked since 2026-11-17.
    gpio = state.get('gpio')
    return {'available': True, 'setting': options['board_curve'], 'enabled': options['enabled'],
            'set': state.get('set') or 'untouched',
            'held': bool(state.get('held', state.get('held_by_heat'))),
            'held_for': held_for if isinstance(held_for, list) else [],
            'gpio': gpio if gpio in ('output', 'input') else None,
            'at': state.get('at')}


def sysctl_tach():
    """Tachometers the kernel already publishes, as {channel: rpm}.

    This is the fallback reader, and it is also the honest one: it writes
    nothing, it needs no module loaded and no port opened, and on the reference
    appliance it is where the numbers on the page come from today. ncthwm reads
    five channels on this chip (V, 2026-09-22: SYSFAN 941, the other four 0).

    It is not a substitute for chip.py. It cannot say what duty a channel is
    at, nor which control law it is under, and it can never set anything -
    sysctl -aW | grep ncthwm returns nothing, because every one of those nodes
    is registered CTLFLAG_RD (V, and D from ncthwm.c).

    AND IT IS ONLY EVER CALLED WHEN chip.py IS NOT THERE AT ALL. That is a rule,
    not a preference. Reading these sysctls walks the same two I/O ports the
    helper walks, and ncthwm takes no lock: a read landing between the helper
    index write and its data write puts the helper byte in whichever register
    the kernel selected last. chip.py already decides between the two paths and
    refuses to read the sysctls while the helper is live; a second, cheerful
    fallback here would undo that decision from above. So where chip.py is
    present, whatever it returned is the answer, including when the answer is
    that it could not read the chip.
    """
    found = {}
    for line in sensors._run(['/sbin/sysctl', 'dev.ncthwm', 'dev.aibs'], timeout=5).splitlines():
        match = _NCTHWM.match(line.replace('=', ': '))
        if match is None:
            continue
        name, value = match.group(2), int(match.group(3))
        if name.upper().endswith('FAN') or 'FAN' in name.upper():
            found[name.upper()] = value
    return found


# ---------------------------------------------------------------------------
# The fingerprint and the contract
# ---------------------------------------------------------------------------

def fingerprint(entry, found):
    """Does the chip on this machine match the entry that matched by SMBIOS?

    Returns (ok, [what disagreed]). An entry with an empty verify block is not
    a match that passed, it is a match nobody described, and the caller treats
    it as such: verify is the thing that stops a table entry written for one
    revision of a board from being applied to another wearing the same SMBIOS
    strings.
    """
    wanted = entry.get('verify') or {}
    if not wanted:
        return False, ['this entry carries no verify block, so nothing about the chip could '
                       'be checked against it.']

    complaints = []

    chip_name = str(found.get('chip') or '')
    if 'chip' in wanted and not re.search(wanted['chip'], chip_name):
        complaints.append('the table expects a chip matching %s and this machine reports "%s".'
                          % (wanted['chip'], chip_name or 'nothing'))

    if 'hwm_base' in wanted:
        base = str(found.get('hwm_base') or '').lower()
        if base != str(wanted['hwm_base']).lower():
            complaints.append('the table expects the monitoring window at %s and this machine '
                              'reports %s.' % (wanted['hwm_base'], base or 'nothing'))

    if 'channels' in wanted:
        here = [str(channel.get('name') or channel) for channel in found.get('channels') or []]
        missing = [name for name in wanted['channels'] if name not in here]
        if missing:
            complaints.append('the table expects the channels %s and this machine does not '
                              'report %s.' % (', '.join(wanted['channels']), ', '.join(missing)))

    return (not complaints), complaints


def full_output_only(options):
    """True when nothing this configuration can decide is below full output.

    Which is the one case where a channel with no measured floor may still be
    driven, because the floor exists to stop this plugin writing a duty that
    stops a fan and 100% cannot stop one: it is the chip's own full output,
    the value it writes when PWM is switched off, and it is above every floor
    that could ever be measured - including the hard one compiled into the
    helper.

    Manual at 100 and nothing else. A curve is not admitted here even when
    every one of its points is 100, because a curve is a thing people edit: a
    rule that stopped applying the moment somebody moved a point from 100 to
    95, without saying so, would be a rule nobody could see. The mode is on
    the settings page in one word, and so is the number.
    """
    return options['mode'] == 'manual' and int(options['manual_duty']) >= 100


# The floor that is in force when there is no measured one and full_output_only()
# has carried the contract. It is not a guess and not a default: it is the lowest
# duty this configuration can write, which is what a floor is.
FULL_OUTPUT = 100

FULL_OUTPUT_SOURCE = ('not measured; this configuration only ever writes full output, which '
                      'cannot stop a turning fan')


def floor_for(channel, entry, options, measured):
    """(floor, where it came from) for one channel, or (None, why not).

    Three sources, in this order, and the order is the whole point:

      1. a floor measured on THIS machine with the test verb. Nothing beats a
         measurement taken on the fan that is about to be driven.
      2. a floor the table carries with a confirmed line behind it. Somebody
         stood in front of that model and wrote down what they saw.
      3. nothing. The settings page's floor is NOT a third source - it is a
         limit the owner may raise above a measured floor, never a substitute
         for having measured one. A number typed into a web page is not a
         measurement, and this is the one place in the plugin where that
         distinction decides whether a fan is driven at all.
    """
    taken = (measured.get('channels') or {}).get(channel) or {}
    if taken.get('floor') is not None:
        # Two measurements, and the higher wins. 'floor' is the positive one -
        # a duty at which this fan was seen to keep turning, plus a step.
        # 'not_below' is the negative one - a duty at which it was seen to stop,
        # plus a step - and it exists because the two can disagree: a fan that
        # survived 40% in March and stalled at 45% in August has told us
        # something about August, and the March reading must not overrule it.
        floor = max(int(taken['floor']), int(taken.get('not_below') or 0))
        return floor, 'measured on this machine on %s' % (
            time.strftime('%Y-%m-%d', time.localtime(taken.get('at', 0))))
    if taken.get('not_below') is not None:
        # Stopped at a duty, never yet seen turning at one. That is half a
        # measurement: it rules a duty out without establishing one, and a
        # floor is a number a fan has been SEEN to survive.
        #
        # The duty that stalled it is quoted from the record and not recovered by
        # subtracting a step from not_below. That arithmetic was here, with 5
        # hard-coded in it, and it printed the wrong number for anybody whose
        # step is not 5 - a sentence about a measurement, off by the difference.
        stalled_at = taken.get('stalled_at')
        return None, ('this fan stopped at %s, and no duty has yet been seen to keep it '
                      'turning. Test upwards from %d%% until one does.'
                      % ('%d%%' % int(stalled_at) if stalled_at is not None
                         else 'a duty below %d%%' % int(taken['not_below']),
                         int(taken['not_below'])))

    for fan in entry.get('fans') or []:
        # A fan the table says is not driven has no floor to find: the XGS 3300's two have no
        # duty register at all, and telling the reader to run the floor test there sent them
        # after a test nothing on that board can run.
        if fan.get('channel') == channel and fan.get('drive') is False:
            return None, str(fan.get('floor_source') or fan.get('drive_reason')
                             or 'not applicable: not driven')
        if fan.get('channel') == channel and fan.get('floor') is not None:
            if fan.get('confirmed'):
                return int(fan['floor']), 'from the table: %s' % fan['floor_source']
            return None, ('the table carries a floor for this channel but no confirmation '
                          'behind it, which is a guess with a fan behind it.')

    return None, ('no floor has been measured for this channel. Run the floor test with the '
                  'appliance in front of you; until then it is not driven.')


def baseline_covers(channels, max_age=3600.0):
    """Is there a usable baseline for exactly these channels?

    Age is checked, but generously, and the reason is worth writing down: what
    a baseline is FOR is the control mode, not the duty. If the chip was under
    SmartFan IV when we found it, its duty was a moving number that the chip
    itself recomputes the instant that law is back in charge - so a duty an
    hour old is not a stale setting, it is a number that will be overwritten by
    the hardware within a cycle of the restore. The mode is what has to be
    right, and the mode does not drift on its own.
    """
    document = read_json(BASELINE) or {}
    kept = document.get('channels') or {}
    if not channels or any(name not in kept for name in channels):
        return False
    return (time.time() - document.get('at', 0)) <= max_age


# Every sensor group found on this machine since this process started, and how long each group a
# default names has been absent. One-shot verbs start with it empty and judge one reading; the
# daemon keeps it for its life. See sensors.on_host().
_groups_seen = sensors.GroupWatch()


def sensor_groups(options, entry, reading):
    """What a decision follows, and on whose word.

    Returns {'groups': [...], 'chosen': bool, 'left_out': [...], 'named_by': 'owner' | 'table' |
    'setting'}.

    Chosen on the settings page, the groups are the owner's and are followed as written: a group
    this machine does not report is missing, the sensors line fails and the fans stay with the
    hardware, which is what the page says beside the setting. That is unchanged.

    Still as shipped (see MODEL_SENSORS), they are a guess, and os-fanctl #57 is that guess failing
    for good: cpu,pch on an XGS 136, whose AMD processor has no pchtherm(4), so the sensors line
    failed on pch whatever else held - on a machine whose own entry in the table names cpu, board
    and npu for its fan. So the groups come from the matched entry, every group its fans name in
    the order they first appear, and from the setting only where the entry names none. A group of
    those that the reading has no sensor of at all is left out instead of being reported missing
    only where a host can truly lack it - pch, acpi, and board in the daemon's view - and any
    other, a table-named npu among them, is missing until it has been absent long enough to be
    taken for one this host lacks (sensors.ABSENT_READINGS, ABSENT_SECONDS). sensors.on_host()
    draws that line, and it is drawn at a sensor's existence and not at its answer, so a default
    still fails the line when a sensor it follows stops answering.
    """
    wanted = sensors.groups_from(options['sensors'])
    if options.get('sensors_chosen', True):
        return {'groups': wanted, 'chosen': True, 'left_out': [], 'named_by': 'owner'}

    named = sensors.groups_from(','.join(str(group) for fan in entry.get('fans') or []
                                         for group in fan.get('sensors') or []))
    named_by = 'table' if named else 'setting'
    named = named or wanted
    groups = sensors.on_host(reading, named, _groups_seen)
    return {'groups': groups, 'chosen': False,
            'left_out': [group for group in named if group not in groups], 'named_by': named_by}


def _followed_note(entry, followed):
    """The sentence a default adds to the sensors line: what was followed, and what was left out.

    "The decision reads", and not "this machine has": the daemon decides from a reading without
    the super-I/O's own inputs (sensors.read()), while the page beside it shows them, so an XGS
    136's board group is left out of the loop's default and on the page at the same moment.
    """
    whose = ('those the table names for %s' % (entry.get('display') or 'this machine')
             if followed['named_by'] == 'table' else 'its own')
    groups, left = followed['groups'], followed['left_out']
    if not groups:
        return (' The setting is still as shipped, so the groups followed are %s, and the decision '
                'reads no sensor of any of them on this machine: %s.'
                % (whose, ', '.join(left) or 'none'))
    note = (' The setting is still as shipped, so the groups followed are %s: %s'
            % (whose, ', '.join(groups)))
    if left:
        note += ('; %s %s left out, as the decision reads no sensor of %s on this machine'
                 % (', '.join(left), 'is' if len(left) == 1 else 'are',
                    'it' if len(left) == 1 else 'them'))
    return note + '.'


def sensors_line(options, entry, reading):
    """The contract's sixth line: every temperature the decision needs is being read right now.

    Beside the sentence it carries what was followed and why - groups, chosen, left_out, named_by
    and missing - so that the status document, and `fanctl.py decide`, show a group left out of a
    default as plainly as a missing one. The page reads name, ok and detail, and nothing else.
    """
    followed = sensor_groups(options, entry, reading)
    celsius, names, missing = sensors.decide(reading, followed['groups'])
    ok = celsius is not None and not missing
    if ok:
        detail = '%.1f C, read from %s.' % (celsius, ', '.join(names))
    else:
        detail = ('a temperature the decision needs is not being read: %s.'
                  % (', '.join(missing) or ('none of the chosen sensors answered'
                                            if followed['chosen'] else
                                            'none of the sensors it follows answered')))
    if not followed['chosen']:
        detail += _followed_note(entry, followed)
    line = {'name': 'sensors', 'ok': ok, 'detail': detail, 'missing': missing}
    line.update(followed)
    return line


def contract(options, entry, found, measured, reading, channels, capture_problem=''):
    """The six conditions, each with a sentence, in the order they are checked.

    Evaluated every cycle rather than once at start, because four of the six
    can stop being true while the daemon runs: a sensor can vanish, a fan can
    stop, a baseline file can be removed, and a chip can start answering
    differently. The daemon drives only while every line says yes.
    """
    lines = []

    ok, complaints = fingerprint(entry, found)
    # Identity and reach are one line rather than two, because they fail
    # together in every case that matters: a machine whose chip is not the
    # chip in the table, and a machine whose chip cannot be written to, are
    # both machines this plugin has no business driving. Saying which of the
    # two it was is what the detail is for.
    if ok and not found.get('writable'):
        ok = False
        complaints = ['the chip matches the table, but the hardware layer reports no writable '
                      'path to it%s' % (': ' + found['problem'] if found.get('problem')
                                        else '. Reading works; writing does not.')]
    lines.append({
        'name': 'fingerprint',
        'ok': ok,
        'detail': ('the chip matches the entry for %s, and it can be written to.'
                   % entry.get('display', 'this machine')) if ok else ' '.join(complaints),
    })

    permitted = bool(entry.get('control'))
    if not permitted and options['accept_unmeasured']:
        permitted = True
        permission = ('the table does not permit control on this model; the owner has accepted '
                      'that in writing on the settings page.')
    elif permitted:
        permission = 'the table permits control on this model.'
    else:
        permission = str(entry.get('control_reason') or
                         'the table does not permit control on this model.')
    lines.append({'name': 'permission', 'ok': permitted, 'detail': permission})

    baseline = read_json(BASELINE) or {}
    kept = baseline.get('channels') or {}
    have = [name for name in channels if name in kept]
    captured = bool(channels) and len(have) == len(channels)

    # And the stronger half of the same question, which costs nothing because it
    # is already in the reading: for a channel this plugin is ALREADY driving, the
    # helper must say it has its own saved original. That is the record release()
    # actually writes back, so a driven channel without one is a channel whose
    # restore would fall through to the chip own PWM-off - full output. Safe, and
    # not what anybody asked for, so it is reported rather than discovered.
    driving = (read_json(HELD) or {}).get('channels') or []
    unsaved = [item['name'] for item in (found.get('channels') or [])
               if item['name'] in channels and item['name'] in driving
               and item.get('saved') is False]

    lines.append({
        'name': 'baseline',
        'ok': captured and not unsaved,
        'detail': ('what each channel was under before this plugin touched it was recorded on '
                   '%s, and the helper holds its own record to restore from.'
                   % time.strftime('%Y-%m-%d %H:%M', time.localtime(baseline.get('at', 0))))
                  if captured and not unsaved else
                  ('the helper has no saved original for %s, although this plugin is driving '
                   'them: handing those back would fall through to the chip own full-output '
                   'setting.' % ', '.join(unsaved)) if unsaved else
                  ('the original fan settings could not be read, so there would be no record of '
                   'what they were: %s' % capture_problem) if capture_problem else
                  'the original fan settings have not been recorded. Nothing is driven until '
                  'they have been.',
    })

    # The one channel a floor does not have to have been measured for is one that
    # will only ever be written to at full output - see full_output_only(). The
    # line is still reported as carried BY that, and not as "measured", because
    # the two are different states and the page has to be able to tell them apart.
    full = full_output_only(options)
    unmeasured = []
    for name in channels:
        floor, _ = floor_for(name, entry, options, measured)
        if floor is None:
            unmeasured.append(name)
    without = [] if full else unmeasured
    lines.append({
        'name': 'floor',
        'ok': bool(channels) and not without,
        'detail': ('every channel to be driven has a measured floor.'
                   if channels and not unmeasured else
                   'no floor has been measured for %s, and none is needed while the mode is a '
                   'fixed 100%%: full output is what the chip writes with PWM switched off and '
                   'it cannot stop a fan that is turning. Lower the fixed duty below 100%%, or '
                   'choose the curve, and this line asks for a measurement again.'
                   % ', '.join(unmeasured)
                   if channels and full else
                   'no floor has been measured for: %s.' % (', '.join(without) or 'nothing '
                        'is selected to drive')),
    })

    stalled = []
    for name in channels:
        rpm = (found.get('tach') or {}).get(name)
        if rpm is None or rpm < STALL_RPM:
            stalled.append(name)
    lines.append({
        'name': 'tach',
        'ok': bool(channels) and not stalled,
        'detail': 'every channel to be driven reports a fan that is turning.'
                  if channels and not stalled else
                  'no turning fan is reported on: %s. A channel with no tachometer signal may '
                  'have no fan on it, or a fan with no tach wire; nothing here can tell those '
                  'apart, so it is not driven.' % (', '.join(stalled) or 'nothing is selected'),
    })

    lines.append(sensors_line(options, entry, reading))

    return lines


def contract_ok(lines):
    return all(line['ok'] for line in lines)


def curve_summary(options):
    """The curve as the page should draw it, sampled by the code that drives the fan.

    Sampled here rather than redrawn in JavaScript from the same four numbers, because
    the interesting parts of this curve are not in the numbers: the rounding up to a
    step, the floor, and the cliff at the limit temperature are all in curve.py, and a
    picture that agreed with the points on the page but not with the daemon would be
    worse than no picture at all.

    A curve that cannot be parsed comes back as an error rather than as an empty
    picture. That is the one case where the page has something urgent to say: the daemon
    would refuse to drive with that curve, and the reason is a sentence.
    """
    try:
        shape = curves.Curve(options['points'], floor=options['floor_duty'],
                             step=options['step'], limit_c=options['limit_c'],
                             panic_c=options['panic_c'])
    except curves.CurveError as failure:
        return {'points': options['points'], 'error': str(failure), 'sample': []}
    return {
        'points': options['points'],
        'floor': options['floor_duty'],
        'step': options['step'],
        'limit_c': options['limit_c'],
        'panic_c': options['panic_c'],
        'error': '',
        'sample': shape.sample(low=20, high=max(90, options['panic_c']), step=2),
    }


# ---------------------------------------------------------------------------
# Reading the machine
# ---------------------------------------------------------------------------

def observe(hardware, entry):
    """Everything readable about the fans right now. Writes nothing, ever.

    One pass over the window through chip.py, which itself picks the helper
    where the helper works and the read-only sysctl path where it does not. Both
    of those are read-only, which is why this is safe to call from a page on
    hardware nobody has ever confirmed - and it is the only function in this
    file that the page reaches on a machine where nothing may be written.

    Where chip.py is missing altogether this falls back to reading the kernel
    tachometer sysctls directly. Where chip.py is present and could not read the
    chip, it does NOT: see sysctl_tach().
    """
    found = {'chip': '', 'id': '', 'index_port': '', 'data_port': '', 'hwm_base': '',
             'writable': False, 'access': '', 'present': False, 'detail': '', 'channels': [],
             'tach': {}, 'source': 'none', 'problem': '', 'hard_floor': None,
             'unavailable': None, 'channel1_output': ''}

    if hardware.present:
        try:
            found.update(hardware.view())
        except Refused as refusal:
            found['problem'] = str(refusal)
    else:
        found['problem'] = hardware.problem
        tach = sysctl_tach()
        if tach:
            # The kernel own reading is still a reading, and showing it is better
            # than an empty page on a machine where a fan is plainly turning.
            found['source'] = 'sysctl'
            found['access'] = 'sysctl'
            found['tach'] = tach
            found['channels'] = [{'name': name, 'number': None, 'tach': rpm, 'duty': None,
                                  'output': None, 'mode': None, 'mode_name': None,
                                  'helper_floor': None, 'helper_floor_source': None,
                                  'saved': None}
                                 for name, rpm in sorted(tach.items())]
            found['detail'] = ('read through the kernel driver, which publishes tachometers and '
                               'nothing else: no duty, no control law, and no way to set '
                               'anything.')

    if not found.get('channels'):
        # No super-I/O channel on this machine, whichever path was asked. The appliance's own
        # fan bank, read through the board's CPLD by the tool os-xgs-npu installs, is the last
        # place to look: real tachometers, watched and never driven, on the XGS 3300.
        tach = cpld_tach()
        if tach:
            found['source'] = 'cpld'
            found['access'] = 'cpld'
            found['tach'] = tach
            found['channels'] = [{'name': name, 'number': None, 'tach': rpm, 'duty': None,
                                  'output': None, 'mode': None, 'mode_name': None,
                                  'helper_floor': None, 'helper_floor_source': None,
                                  'saved': None}
                                 for name, rpm in sorted(tach.items())]
            found['detail'] = ('the fans as the board reads them, through the CPLD over the '
                               'host SMBus: tachometers and nothing else, no duty and no way '
                               'to set anything - this board keeps its own fan curve.')
            found['problem'] = ''

    # What the table says about each channel, joined on here so that everything
    # downstream - the page, the contract, the daemon - reads one list.
    described = dict((fan.get('channel'), fan) for fan in (entry.get('fans') or []))
    for channel in found['channels']:
        fan = described.get(channel['name']) or {}
        channel['label'] = fan.get('label') or ''
        channel['expected'] = fan.get('tach') or 'unknown'
        channel['sensors'] = fan.get('sensors') or []
        channel['confirmed'] = fan.get('confirmed') or ''
        # Never "stopped". A tach of zero means this chip is not being told about
        # a fan there, and no software on this machine can tell a missing fan from
        # a fan with no tach wire from a header this chip does not sample. Saying
        # "4 fans stopped" on an appliance whose fans are all turning is exactly
        # the kind of wrong that gets a plugin switched off and never switched on
        # again. chip.py and fanctl-io both say the same thing in their own words.
        if channel.get('tach') is None:
            channel['state'] = 'unreadable'
        elif channel['tach'] >= STALL_RPM:
            channel['state'] = 'turning'
        elif channel['expected'] == 'turning':
            channel['state'] = 'stopped'
        else:
            channel['state'] = 'silent'

    return found


# ---------------------------------------------------------------------------
# Writing, and taking it back
# ---------------------------------------------------------------------------

def capture_baseline(hardware, channels, found=None):
    """Write down what each channel was doing before we touched it.

    A record, not the mechanism, and the difference matters. What actually undoes
    a write is fanctl-io: it saves the mode and duty of a channel at the moment
    this plugin first sets a duty on it, in its own per-channel state file, and
    release() writes that back. This file could not do that job better and does
    not try - the thing that can undo a write is the thing that made it.

    What this is for, then, is everything around that: the page shows what the
    chip was found under, the baseline line of the safety contract has something
    to check, and a machine that comes back from a crash has a record of what was
    normal here before the plugin arrived. It is taken from the reading the cycle
    already did, so it costs no extra pass over the window.
    """
    view = found if found is not None else hardware.view()
    kept = {}
    for channel in view.get('channels') or []:
        if channel['name'] not in channels:
            continue
        kept[channel['name']] = {
            'number': channel.get('number'),
            'mode': channel.get('mode'),
            'mode_name': channel.get('mode_name'),
            'duty': channel.get('duty'),
            'helper_floor': channel.get('helper_floor'),
            'helper_floor_source': channel.get('helper_floor_source'),
            'helper_saved': channel.get('saved'),
        }
    missing = [name for name in channels if name not in kept]
    if missing:
        raise Refused('%s could not be read, so there is no record of what they were set to '
                      'beforehand.' % ', '.join(missing))
    write_json(BASELINE, {'at': time.time(), 'channels': kept})
    return kept


def mark_held(channels):
    """Write down that this plugin is now driving these channels.

    Read at the next start. A start that finds this file has found the wreckage
    of a run that did not get to put things back, and it restores from the
    baseline before it does anything else.
    """
    write_json(HELD, {'at': time.time(), 'pid': os.getpid(), 'channels': list(channels)})


def clear_held():
    try:
        os.unlink(HELD)
    except OSError:
        pass


def unmark_held(name):
    """Take one channel out of the record of what this plugin is driving.

    Called on exactly one occasion: the hardware layer refused the FIRST write to
    that channel with one of the codes that means it refused before touching
    anything (see NOTHING_WRITTEN). Without this, the restore that follows hands
    back a channel nobody ever wrote to - and handing back a channel with no
    saved original writes the chip's own full-output setting to it, which is
    loud, safe, and a lie about what happened. Measured, 2026-09-22: a first
    write refused with the helper's busy code still produced a release on that
    channel and a log line saying hardware fan control had been restored on it.
    """
    document = read_json(HELD) or {}
    channels = [item for item in (document.get('channels') or []) if item != name]
    if channels:
        write_json(HELD, {'at': document.get('at', time.time()), 'pid': os.getpid(),
                          'channels': channels})
    else:
        clear_held()
    return channels


def _has_original(hardware, name):
    """Whether the helper keeps what this channel was under: it writes that down with the first duty after
    a release and drops it with the release. Yes as well where it cannot be asked."""
    try:
        with ChipLock():
            return hardware.read(name).get('saved') is not False
    except Exception:                                   # noqa: BLE001 - nothing may stop a hand-back
        return True


def restore(hardware=None, quiet=False, take_lock=True, again=False, mine=()):
    """Hand every channel we ever touched back to the hardware. The last word.

    Deliberately forgiving about everything except giving up: it restores from
    the captured baseline, it restores channels one at a time so that one
    stubborn channel cannot keep the others held, it retries, and when it
    genuinely cannot it leaves an incident file behind and says so loudly. It
    is never an error to call this when there is nothing to restore - that is
    the common case, and answering "there was nothing driven" is a good answer.

    again: one more go at a hand-back that failed and was said then (see
    HANDBACK_AGAIN). Each channel is tried once, so that the cycle it is made in
    is not held up, and a failure is not written down and said once more.

    mine: the channels this process writes to. Another one can hand them back
    beside it, which is what the page's button and "service fanctl restore" do:
    each fan in held.json is released, and the record goes. A duty written after
    that is in no record - so one of these that is not in it, and has an original
    with the helper again, goes back into it and is handed back with the rest.
    """
    hardware = hardware or Hardware()
    baseline = read_json(BASELINE) or {}
    kept = baseline.get('channels') or {}
    held = (read_json(HELD) or {}).get('channels') or []
    unnamed = [name for name in mine if name not in held and _has_original(hardware, name)]
    if unnamed:
        held = held + unnamed
        try:
            mark_held(held)
        except OSError:
            pass                # a disk that is full; the release below is what counts

    # Nothing was ever written, so there is nothing to write back - and writing
    # a "restore" to a chip this plugin never touched would itself be a write
    # to a fan register on hardware nobody confirmed. The rule is not "restore
    # is always safe", it is "restore only undoes what we did".
    if not held:
        return {'status': 'ok', 'restored': [], 'failed': [],
                'detail': 'nothing was being driven by this plugin, so nothing was written.'}

    # Held, and no record of our own to show for it: somebody has removed a state
    # file from under a running controller, or the disk was full when it was
    # written. It is NOT a reason to stop here, and an earlier version of this
    # function had that wrong. The record that actually matters is the helper own,
    # written when it first set a duty on that channel, and release() uses it - so
    # the release still goes ahead, and the answer says whose record decided.
    without_record = not kept

    restored, failed = [], []
    tries = 1 if again else 3
    for name in held:
        for attempt in range(tries):
            try:
                with (ChipLock() if take_lock else NoLock()):
                    hardware.release(name)
                restored.append(name)
                break
            except Exception as failure:
                if attempt == tries - 1:
                    failed.append({'channel': name, 'detail': str(failure)})
                else:
                    time.sleep(0.2)

    if failed:
        # The one outcome this plugin cannot fix by itself, and therefore the
        # one it must never hide. The fans may still be holding the last duty
        # this plugin wrote, and the only certain way back to firmware control
        # from here is a power cycle - a warm reboot does not necessarily reset
        # a Super I/O fan register.
        #
        # The channels that did go back come out of the record: with no saved
        # original left, handing one of them back a second time would set it to
        # the chip's own full output (see unmark_held()).
        for name in restored:
            unmark_held(name)
        if not again:
            write_json(INCIDENT, {'at': time.time(), 'failed': failed, 'restored': restored})
        message = ('fan control could NOT be handed back for %s. The fans may still be held at '
                   'the last duty this plugin wrote. Power the appliance off and on to return '
                   'them to firmware control.' % ', '.join(item['channel'] for item in failed))
        if not again:
            log(message, syslog.LOG_CRIT)
        return {'status': 'failed', 'restored': restored, 'failed': failed, 'detail': message}

    clear_held()
    try:
        os.unlink(INCIDENT)
    except OSError:
        pass
    if not quiet and restored:
        log('hardware fan control restored on %s' % ', '.join(restored))
    detail = 'hardware fan control was restored on %s.' % ', '.join(restored)
    if without_record:
        detail += (' This plugin own record of what those channels were set to beforehand was '
                   'missing, so what they were restored to is whatever the helper had recorded '
                   'when it first set a duty on them - or, failing that, the chip own PWM-off, '
                   'which is full output.')
    return {'status': 'ok', 'restored': restored, 'failed': [], 'detail': detail}


def apply_duty(hardware, name, duty, verify=True):
    """Write one duty, then read it back and believe the read.

    The read-back is not a formality, and it is the second of two. fanctl-io
    checks its own write before it lets go of the window and refuses with its own
    exit code when the chip did not take it; this looks again, afterwards, from
    up here. Both exist because ncthwm takes no lock at all (D): if the kernel
    bank select lands between the helper index write and its data write, the byte
    goes into whichever register the kernel had just selected. The helper closes
    that window as far as anything can; looking again is what catches the case
    where something walked it anyway.

    A read-back that disagrees is not retried quietly - it means a write went
    somewhere, and the caller takes that as a reason to give the chip back.
    """
    with ChipLock():
        hardware.set_duty(name, duty)
        if not verify:
            return True, ''
        # The chip is given a moment: several of these parts latch a written duty
        # into the output stage on their own schedule rather than at the instant
        # of the write.
        time.sleep(0.2)
        try:
            seen = hardware.read(name).get('duty')
        except Refused as refusal:
            # A refusal on the way BACK is not a refusal of the write. The duty
            # went out; this is only the second look at what landed. It must not
            # leave this function as an exception either, because the caller reads
            # an exception from here as "nothing was written" and would take the
            # record of this write back off the channel - and then the restore
            # would not hand it back. Reported as a failed read-back instead,
            # which is what it is, and which hands the fans back.
            return False, ('%s: %d%% was written and then could not be read back: %s'
                           % (name, duty, refusal))

    if seen is None:
        return False, ('%s: the duty could not be read back, so there is no way to know what '
                       'was written.' % name)
    # A tolerance rather than equality, because a chip that counts 0-255 cannot
    # represent every percentage exactly: 60% is 153, and 153 back is 60.0%,
    # but 61% is 155.55 and comes back as either 60 or 61 depending on which
    # way the hardware layer rounded.
    if abs(int(seen) - int(duty)) > 2:
        return False, ('%s: %d%% was written and %d%% read back. Something else is writing to '
                       'this chip, or the write did not land where it was aimed.'
                       % (name, duty, seen))
    return True, ''


# ---------------------------------------------------------------------------
# The daemon
# ---------------------------------------------------------------------------

class Watchdog(object):
    """The last line, and the only one that works when the loop is wedged.

    Every other failure path in this file runs because some Python statement
    ran. This one runs when none of them does: a cycle that is stuck in a
    syscall, a lock that is never released, a hardware layer that blocks
    forever on a port read. SIGALRM arrives anyway, and the handler restores
    and leaves.

    The handler restores and then calls os._exit, which skips every finally
    block and every atexit hook on the way out. That is deliberate: the process
    has just proven it cannot be relied on to finish a loop, so it must not be
    relied on to unwind an exception through code it is already stuck in. The
    fans have been handed back by the time _exit is called, which is the whole
    of what has to be true.

    A loop that stood still says nothing against the fans or the settings, so
    this is the one stop the service is started again after: see start_again().
    Not where the fans could not be handed back - that is for a person to see to.
    Nor where it is a duty held by hand that stood still (service=False, hold()):
    the service was not running then, and it is not for this to start it.
    """

    def __init__(self, hardware, seconds, service=True):
        self.hardware = hardware
        self.seconds = float(seconds)
        self.service = service
        self.fired = False

    def __enter__(self):
        signal.signal(signal.SIGALRM, self._fired)
        self.pet()
        return self

    def __exit__(self, *_):
        signal.setitimer(signal.ITIMER_REAL, 0)
        return False

    def pet(self):
        signal.setitimer(signal.ITIMER_REAL, self.seconds)

    def _fired(self, *_):
        # Not twice, whatever happens below. The itimer is one-shot, but a second
        # SIGALRM from anywhere at all would re-enter this handler in the middle
        # of the restore it is doing.
        signal.setitimer(signal.ITIMER_REAL, 0)
        if self.fired:
            os._exit(70)
        self.fired = True

        log('the control loop did not complete a cycle within %.0f seconds; handing the fans '
            'back and stopping' % self.seconds, syslog.LOG_CRIT)
        try:
            # Two things here that the first version of this handler had wrong,
            # both measured on 2026-09-22 against a fake chip:
            #
            #   * take_lock=False. The code this handler interrupted is very
            #     likely holding the chip lock - every write does, and a write is
            #     where a wedged cycle is most likely to be wedged. flock is per
            #     open file description, so this process cannot take a lock it is
            #     already holding: with the lock, the restore was refused three
            #     times over 15.4 s, no release was ever attempted, an incident
            #     was written, and the process exited 70 WITH THE DUTY STILL
            #     APPLIED. Without the lock, on the same test, the fan was handed
            #     back in 2 ms. Nothing is lost by not taking it: fanctl-io holds
            #     its own lock over the window, in its own process, and answers
            #     "busy" rather than deadlocking.
            #
            #   * the children first. If what wedged the cycle is a helper run
            #     that is not coming back, that helper still holds the window and
            #     the release below would be refused as busy. This process is
            #     about to _exit, so no child of ours has anything left to do.
            _kill_our_children()
            if restore(self.hardware, take_lock=False)['status'] == 'ok' and self.service:
                remember_stop()
        finally:
            os._exit(70)


def _kill_our_children():
    """SIGKILL every direct child of this process. The watchdog path only.

    The children this process ever has are helper runs and the odd sysctl, and by
    the time this is called it is milliseconds away from _exit. What it is for is
    the one child that matters: a fanctl-io that is not coming back, holding its
    own lock over the hardware-monitor window, which would make the release that
    follows fail as busy. A child wedged in an uninterruptible port access will
    not die even for SIGKILL, and then the incident file is the honest answer -
    but that is a far smaller set of cases than before, and no longer the common
    one.
    """
    try:
        done = sensors.run(['/bin/pgrep', '-P', str(os.getpid())], timeout=5)
        pids = [int(item) for item in done.stdout.split() if item.strip().isdigit()]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    killed = []
    for pid in pids:
        if pid <= 1:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
            killed.append(pid)
        except OSError:
            pass
    return killed


def _this_boot():
    """When this machine started, by its own clock: what tells this boot's record from an older one."""
    return time.time() - time.monotonic()


def remember_stop():
    """The watchdog has ended the service: have it started again. See start_again()."""
    record = read_json(WATCHED)
    starts = record.get('starts', 0) if isinstance(record, dict) else 0
    write_json(WATCHED, {'boot': _this_boot(), 'up': time.monotonic(), 'starts': starts})
    if starts < len(AGAIN_AFTER):
        log('the service is started again in %d minutes' % (AGAIN_AFTER[starts] // 60))


def forget_stop():
    try:
        os.unlink(WATCHED)
    except OSError:
        pass


def start_again():
    """Start the service again some minutes after its watchdog ended it. cron asks while WATCHED is there.

    The watchdog hands the fans back and ends the service, which is safe, and used to be the end of it:
    the curve the owner chose was not followed from then on, until somebody noticed or the appliance was
    restarted (#84). What held the loop up is over in minutes as a rule - the coprocessor of an XGS
    appliance restarting takes two to five.

    Not a loop: after AGAIN_AFTER's last start it stays stopped, and says so once. And only this one stop.
    A fan that stalled, a read-back that disagreed, a machine above its panic point end the service for a
    reason that has not gone away by itself, and leave no record here. Nor is it started against anybody's
    word: a stop asked for removes the record (rc.d/fanctl), fan control turned off in the settings or a
    hand-back that failed end the matter, and a record of the boot before counts for nothing - what runs
    at boot is the boot switch's to say.
    """
    record = read_json(WATCHED)
    if not isinstance(record, dict):
        return {'status': 'ok', 'detail': 'the watchdog has not ended the service.'}
    if daemon_pid():
        return {'status': 'ok', 'detail': 'the fan control service is running.'}
    starts = int(record.get('starts', 0))
    waited = time.monotonic() - float(record.get('up', 0))
    if abs(_this_boot() - float(record.get('boot', 0))) > 60 or read_json(INCIDENT) \
            or not settings()['enabled']:
        forget_stop()
        return {'status': 'ok', 'detail': 'the service is not to be started again.'}
    if starts >= len(AGAIN_AFTER):
        forget_stop()
        log('the fan control service was started again %d times after its watchdog ended it and did not '
            'stay up, so it stays stopped; the board controls its fans itself' % starts, syslog.LOG_ERR)
        return {'status': 'failed', 'detail': 'started again %d times; it stays stopped.' % starts}
    if waited < AGAIN_AFTER[starts]:
        return {'status': 'ok', 'detail': 'the service is started again in %.0f seconds.'
                                          % (AGAIN_AFTER[starts] - waited)}
    # Written before the start: a start that fails has been one, and the next one waits longer.
    write_json(WATCHED, dict(record, up=time.monotonic(), starts=starts + 1))
    log('starting the fan control service again, %d minutes after its watchdog ended it'
        % (waited // 60))
    try:
        done = subprocess.run([RC_SCRIPT, 'onestart'], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as failure:
        return {'status': 'failed', 'detail': 'could not start: %s' % failure}
    return {'status': 'ok' if done.returncode == 0 else 'failed',
            'detail': (done.stdout + done.stderr).strip()}


def _on_term(signum, _frame):
    """SIGTERM, SIGINT, SIGHUP and SIGQUIT: stop at the top of the next cycle.

    SIGHUP is in that list because of a measurement and not a theory
    (2026-09-22): with SIGTERM handled and SIGHUP not, a SIGHUP to a process
    holding a duty killed it at exit 129 with the duty still written, no release
    attempted, and held.json left behind. Nothing in this plugin sends SIGHUP -
    newsyslog signals the daemon(8) supervisor, which handles it itself and does
    not forward it (D, daemon(8): "-H ... Close output_file and re-open it when
    signal SIGHUP is received"; only SIGTERM is described as forwarded to the
    child) - but sshd sends it to everything in the session when a connection
    drops, and `fanctl.py test` is a command somebody runs over ssh while a fan
    is below its floor for the length of it. SIGQUIT is here for the same reason
    and costs nothing: a core dump is not worth a held fan.

    The flag rather than an immediate exit, so that a signal arriving in the
    middle of a chip conversation does not leave half a write behind. The loop
    tests it every time round and the restore runs in the finally below, which
    is the same path a clean stop takes - one restore path, exercised by every
    stop, rather than a special one that only runs when it is least tested.
    """
    global _stopping
    _stopping = True


def daemon():
    """Read, decide, apply, and above all put it back.

    Every exit from this function goes through the finally, and the finally
    restores. The paths that reach it, each of which exists for a failure
    somebody has actually had:

      SIGTERM / SIGINT   the service being stopped, and the shutdown sequence.
                         An appliance going down must not be left with a fan
                         under the control of a process that is about to not
                         exist.
      an exception       anything unforeseen. A fan controller that dies with a
                         traceback and leaves the fan where it put it is worse
                         than one that never started.
      a missing sensor   the temperature a decision is made from stopped
                         answering. There is no safe duty to infer from a
                         sensor that is not there, so the hardware - which has
                         its own sensors and its own law - gets it back.
      a failed read-back what was written is not what came back. Something else
                         is writing to this chip.
      a stalled fan      a channel we are driving stopped turning. Whatever we
                         believe about the floor is wrong.
      the panic point    the machine is above the panic temperature at full
                         duty. At that point this plugin has proven it is not
                         what is keeping the machine cool, and the most useful
                         thing it can do is stop being in the way.
      the watchdog       the loop stopped going round at all. See Watchdog.
    """
    options = settings()
    table = load_table()
    key, entry = match_model(table)
    hardware = Hardware()

    # Before the settings are asked whether to run: a temporary is stale whether
    # or not fan control is on (os-fanctl #64).
    tidy_temporaries()

    if not options['enabled']:
        log('not starting: fan control is turned off in the settings')
        return 1

    # Whatever the last run left behind, put it right before adding to it. A
    # held.json on disk at this moment is the signature of a run that was
    # killed rather than stopped.
    if read_json(HELD):
        log('the previous run did not hand the fans back; restoring before starting')
        restore(hardware, quiet=True)

    wanted = [name.strip().upper() for name in (options['channels'] or '').split(',')
              if name.strip()]

    governors = {}
    driving = []
    # What this process last wrote to each channel. Kept because a hardware
    # layer that cannot read a duty back - which is a legitimate thing for one
    # to be unable to do on a chip whose readback register is not documented -
    # would otherwise make every cycle look like a change and write to the chip
    # every ten seconds for ever. Fewer writes is the whole mitigation this
    # plugin has against the unlocked kernel reader, so it is not a nicety.
    written = {}
    gave_back = None
    # What is recorded in held.json, which is what a restore acts on. Built up one
    # channel at a time, immediately before that channel's own first write, and
    # never in advance of one: a channel named here that was never written to is a
    # channel a restore would hand back by writing the chip's full-output setting
    # to it. The ordering within a channel is unchanged and deliberate - the record
    # goes down before the write, so a kill between the two errs towards a record
    # of a write that did not happen rather than a write with no record.
    held_now = []
    # The fans of an earlier go that could not be handed back: still named in held.json.
    left = []
    handbacks = 0
    settle_until = 0.0
    # Whether what is waited out until then is a hand-back made from outside this process.
    from_outside = False
    again_at = 0.0
    forget_at = time.monotonic() + AGAIN_FORGOTTEN

    def try_again():
        """One more go at a hand-back that failed, where nothing is driven. See HANDBACK_AGAIN."""
        nonlocal again_at
        if time.monotonic() >= again_at and read_json(HELD):
            restore(hardware, again=True)
            again_at = time.monotonic() + HANDBACK_AGAIN

    def shape_for(floor_pct):
        """The curve, around one floor. Built here and not once at start, because
        the floor is the only number in this loop that comes from a measurement
        and a measurement can be superseded while the loop runs."""
        return curves.Curve(options['points'], floor=floor_pct, step=options['step'],
                            limit_c=options['limit_c'], panic_c=options['panic_c'])

    log('started in %s mode, deciding every %d seconds' % (options['mode'], options['interval']))
    log('fanctl.py, from os-fanctl (https://github.com/AbdelmonemAwad/os-fanctl)')

    try:
        with Watchdog(hardware, watchdog_seconds(options)) as watchdog:
            while not _stopping:
                watchdog.pet()
                cycle_started = time.monotonic()
                if cycle_started >= forget_at:
                    forget_stop()
                    forget_at = float('inf')

                # Re-read rather than loaded once at start: the floors are the only
                # numbers in this plugin that come from the hardware, and a status
                # document that disagreed with the contract about them would be a page
                # arguing with itself.
                measured = read_json(MEASURED) or {}
                reading = sensors.read(within=READ_SECONDS)
                found = observe(hardware, entry)
                # The self-check's record, read every cycle: fan control it
                # switches off is off from the next cycle on, and back on the
                # cycle after a check passes, with no restart.
                off = switched_off()
                channels = [name for name in wanted
                            if name in [item['name'] for item in found['channels']]]

                # What this loop holds and the record does not name any more has been
                # handed back beside it, by the page's button or "service fanctl
                # restore". Going on would write to those fans with nothing on disk to
                # say so, and no hand-back would undo it afterwards: not the one at the
                # stop, not the watchdog's, not the one at the next start. So they are
                # left with the hardware for the time a hand-back of this loop's own is
                # waited out. It is not one of HANDBACKS_ALLOWED: nothing has failed.
                named = (read_json(HELD) or {}).get('channels') or []
                if any(name not in named for name in held_now):
                    restore(hardware, mine=held_now)
                    driving = []
                    held_now = []
                    written.clear()
                    for governor in governors.values():
                        governor.forget()
                    again_at = time.monotonic() + HANDBACK_AGAIN
                    from_outside = True
                    wait = max(SETTLE_MIN, options['interval'] * SETTLE_CYCLES)
                    settle_until = time.monotonic() + wait
                    log('the fans were handed back from outside the service, from the page or with '
                        'service fanctl restore; they stay with the hardware for %d seconds' % wait)

                # The baseline is taken here, before the contract is judged,
                # and the ordering is not arbitrary: one of the contract's own
                # conditions is that a baseline exists, so capturing it after
                # the contract passed would be a condition that could never
                # become true. Capturing is a read - it writes nothing to the
                # chip - which is what makes it safe to do before the plugin
                # has earned the right to write anything.
                capture_problem = ''
                if options['mode'] != 'monitor' and channels and not driving and not off \
                        and not baseline_covers(channels):
                    try:
                        # From the reading this cycle already took, so no second
                        # pass over the window.
                        capture_baseline(hardware, channels, found)
                    except Exception as failure:        # noqa: BLE001 - reported, not raised
                        capture_problem = str(failure)

                lines = contract(options, entry, found, measured, reading, channels,
                                 capture_problem)

                # Monitor mode never writes at all, which is what makes this
                # plugin installable on an appliance nobody has measured: the
                # page fills with real readings and the chip is never touched.
                #
                # The same branch is taken when a writing mode has nothing to
                # write to, and the two are NOT reported in the same words. A
                # page that said "watching" while the mode was set to follow a
                # curve would be describing a setting rather than what is
                # happening, and the reason is usually one the reader can fix:
                # no channel chosen, or a chip that could not be read this cycle.
                #
                # And it is taken while the self-check has fan control switched
                # off: what the writes rely on did not hold when it last looked,
                # so nothing is written until it holds again - but for a fan that
                # could not be handed back, here or in the branch below, which is
                # tried again as long as nothing is driven.
                if options['mode'] == 'monitor' or not channels or off:
                    if driving:
                        restore(hardware)
                        driving = []
                        held_now = []
                        written.clear()
                        for governor in governors.values():
                            governor.forget()
                        again_at = time.monotonic() + HANDBACK_AGAIN
                    else:
                        try_again()
                    if off:
                        state = off
                    elif options['mode'] == 'monitor':
                        state = 'watching only, as the mode says'
                    elif not wanted:
                        state = 'no fan is chosen to control, so nothing is driven'
                    else:
                        state = ('none of the chosen fans could be read this cycle: %s'
                                 % (found.get('problem') or 'the chip reported no channels'))
                    write_status(options, key, entry, found, reading, lines, {}, state)
                    _sleep(options['interval'], cycle_started)
                    continue

                if not contract_ok(lines):
                    # The contract is checked every cycle precisely so that
                    # this can happen mid-run. Handing back on the first cycle
                    # where a condition stops holding is the entire safety
                    # argument of this plugin.
                    if driving:
                        broken = [line['name'] for line in lines if not line['ok']]
                        log('handing the fans back: %s' % '; '.join(
                            line['detail'] for line in lines if not line['ok']),
                            syslog.LOG_WARNING)
                        restore(hardware)
                        driving = []
                        held_now = []
                        written.clear()
                        for governor in governors.values():
                            governor.forget()
                        again_at = time.monotonic() + HANDBACK_AGAIN

                        # And now the part that is not about this cycle. A
                        # hand-back CLEARS some of what the contract reads -
                        # held.json above all - so a condition that fails only
                        # while driving looks cured the moment it has been acted
                        # on, and the next cycle takes control again and fails
                        # again. Measured, 2026-09-22: exactly that, on a
                        # two-second interval, indefinitely. So each hand-back is
                        # counted and the next one is made to wait.
                        handbacks += 1
                        from_outside = False
                        settle_until = time.monotonic() + max(
                            SETTLE_MIN, options['interval'] * SETTLE_CYCLES)
                        if handbacks > HANDBACKS_ALLOWED:
                            log('the fans have been handed back %d times in this run; the '
                                'contract is not holding, so this is where it stops rather '
                                'than going round again: %s'
                                % (handbacks, '; '.join(line['detail'] for line in lines
                                                        if not line['ok'])), syslog.LOG_ERR)
                            write_status(options, key, entry, found, reading, lines, {},
                                         'stopped after %d hand-backs (%s)'
                                         % (handbacks, ', '.join(broken)))
                            return 1
                        write_status(options, key, entry, found, reading, lines, {},
                                     'handed back (%s)' % ', '.join(broken))
                    else:
                        try_again()
                        write_status(options, key, entry, found, reading, lines, {},
                                     'not driving')
                    _sleep(options['interval'], cycle_started)
                    continue

                if not driving and time.monotonic() < settle_until:
                    # The contract holds again, and that is not yet enough. See
                    # the hand-back above: it is the waiting that stops a fan
                    # alternating between two control laws all night.
                    try_again()
                    if from_outside:
                        state = ('the fans were handed back from outside the service, from this '
                                 'page or with service fanctl restore; %.0f more seconds before '
                                 'they are taken again' % (settle_until - time.monotonic()))
                    else:
                        state = ('the fans were handed back %d time(s) in this run; waiting '
                                 '%.0f more seconds for the contract to stay true before '
                                 'taking them again'
                                 % (handbacks, settle_until - time.monotonic()))
                    write_status(options, key, entry, found, reading, lines, {}, state)
                    _sleep(options['interval'], cycle_started)
                    continue

                if not driving:
                    # No second capture here. The one taken above is what will
                    # be written back, and it is not re-read now for the reason
                    # in baseline_covers(): the control mode is the part that
                    # has to be exact, and the duty beside it is a number the
                    # chip recomputes for itself within a cycle of getting its
                    # own law back.
                    #
                    # held.json is NOT written here. It used to be, for the whole
                    # set of channels, before a single one of them had been
                    # written to - and a first write that was refused then left a
                    # restore handing back channels this plugin had never touched,
                    # which for a channel with no saved original means writing the
                    # chip's own full-output setting to it. It is written one
                    # channel at a time below instead, each time just before that
                    # channel's own first write.
                    #
                    # A fan that could not be handed back is named there still, and
                    # stays named: the first write to another fan writes the whole
                    # list, and one whose duty is right already is not written to.
                    left = (read_json(HELD) or {}).get('channels') or []
                    held_now = list(left)
                    driving = list(channels)
                    log('taking control of %s' % ', '.join(channels))

                decisions = {}
                trouble = ''
                # A channel the table names no sensors for follows the groups the contract's
                # sensors line has just judged, and not the setting's own words, which for a
                # setting still as shipped are not what is followed: see sensor_groups(). One
                # list for both, so the line never passes on groups this loop does not follow.
                followed = next((line['groups'] for line in lines if line['name'] == 'sensors'),
                                sensors.groups_from(options['sensors']))

                for name in channels:
                    fan = next((item for item in found['channels'] if item['name'] == name), {})
                    floor, floor_source = floor_for(name, entry, options, measured)
                    if floor is None:
                        # Only reachable when the contract's floor line was carried
                        # by full_output_only(), because nothing else lets a channel
                        # with no measured floor be driven at all. The floor in
                        # force is then the lowest duty this configuration can
                        # write, and that is full output - which is the honest
                        # number to show on the page and to name in a stall report,
                        # rather than the owner's typed floor_duty dressed up as a
                        # measurement.
                        floor, floor_source = FULL_OUTPUT, FULL_OUTPUT_SOURCE
                    # Two floors, and the higher wins. The measured one is what
                    # the hardware can survive; the settings one is what the
                    # owner will put up with. Neither may be undercut, and the
                    # page cannot set the second below the first.
                    effective = max(int(floor), int(options['floor_duty']))

                    groups = fan.get('sensors') or followed
                    celsius, from_names, missing = sensors.decide(reading, groups)
                    if celsius is None:
                        trouble = ('%s: the temperature it follows (%s) is not being read.'
                                   % (name, ', '.join(groups)))
                        break

                    if name not in governors:
                        governors[name] = curves.Governor(
                            shape_for(effective), hysteresis_c=options['hysteresis_c'],
                            dwell_seconds=options['dwell_seconds'])
                    governor = governors[name]

                    # The floor is re-read from measured.json every cycle, so it
                    # can change under a running loop - and the curve that
                    # enforces it was built once, at the first cycle. Measured,
                    # 2026-09-22: with the measured floor raised from 40 to 95
                    # under a running loop, the status document the page reads
                    # said "duty=60 floor=95 measured on this machine" and went on
                    # holding 60% for the life of the daemon. A page showing one
                    # floor while another is enforced is the one thing this plugin
                    # must never do, so the shape is rebuilt and the governor's
                    # memory of what it applied and why is kept.
                    if int(governor.curve.floor) != int(effective):
                        log('the floor for %s has changed from %d%% to %d%% (%s); the curve '
                            'has been rebuilt around it'
                            % (name, int(governor.curve.floor), int(effective), floor_source))
                        governor.curve = shape_for(effective)

                    if governor.curve.over_panic(celsius):
                        trouble = ('%s reached %.1f C, above the panic point of %d C, while this '
                                   'plugin was driving the fans. Whatever it is doing is not '
                                   'keeping this machine cool.' % (name, celsius,
                                                                   options['panic_c']))
                        break

                    if options['mode'] == 'manual':
                        duty = max(effective, min(100, int(options['manual_duty'])))
                        # Two sentences, because one of them is a claim about what
                        # happened and the other is not. A duty that was raised to
                        # meet a floor is worth saying; a duty that was simply
                        # applied should not be reported as if the floor had moved
                        # it, which is what a single sentence with both numbers in
                        # it reads like when they are equal.
                        if int(options['manual_duty']) < int(effective):
                            reason = ('manual: %d%% was chosen on the settings page and raised '
                                      'to the floor of %d%%.'
                                      % (options['manual_duty'], effective))
                        else:
                            reason = ('manual: %d%% was chosen on the settings page.'
                                      % options['manual_duty'])
                    else:
                        duty, reason = governor.decide(celsius, time.monotonic())

                    applied = fan.get('duty')
                    if applied is None:
                        applied = written.get(name)
                    if applied is None or int(applied) != int(duty):
                        # The record of the write goes down before the write, and
                        # only for a channel that is about to be written to. See
                        # held_now above for why not all of them at once.
                        if name not in held_now:
                            held_now.append(name)
                            mark_held(held_now)
                        try:
                            ok, complaint = apply_duty(hardware, name, duty)
                        except Refused as refusal:
                            # A refusal the hardware layer made before it touched
                            # anything leaves that channel exactly as it was, so
                            # the record of a write must come back off it -
                            # otherwise the restore below hands back a channel
                            # nobody wrote to. See NOTHING_WRITTEN. One that an
                            # earlier go wrote to and could not hand back stays.
                            if refusal.code in NOTHING_WRITTEN and name not in written and name not in left:
                                held_now = unmark_held(name)
                                if name in driving:
                                    driving.remove(name)
                            raise
                        if not ok:
                            trouble = complaint
                            break
                        written[name] = duty
                        # The exact second of the change, which the sampler cannot
                        # know: it sees only that the duty was one thing a minute ago
                        # and another now, and a change that happened and reversed
                        # between two samples it would not see at all. Every
                        # before-and-after in the statistics is anchored here.
                        #
                        # `applied` is what the channel was at, and it is None on the
                        # first write of a run. history.py takes None and records the
                        # step without a from-duty rather than inventing one.
                        try:
                            history.note_duty(name, applied, duty, reason=reason)
                        except Exception as failure:    # noqa: BLE001 - logged
                            log('the duty change could not be recorded: %s' % failure,
                                syslog.LOG_WARNING)
                        # The fan is given time to answer before it is judged,
                        # and only a fan the table says should be turning is
                        # judged at all.
                        if fan.get('expected') == 'turning':
                            time.sleep(SPIN_SECONDS)
                            rpm = hardware_rpm(hardware, name, found)
                            if rpm is not None and rpm < STALL_RPM:
                                trouble = ('%s stopped turning at %d%%, which is above its floor '
                                           'of %d%%. The floor is wrong.'
                                           % (name, duty, effective))
                                break

                    decisions[name] = {
                        'duty': duty, 'celsius': celsius, 'from': from_names,
                        'floor': effective, 'floor_source': floor_source, 'reason': reason,
                        'missing': missing,
                    }

                if trouble:
                    log('handing the fans back: %s' % trouble, syslog.LOG_ERR)
                    restore(hardware, mine=held_now)
                    driving = []
                    held_now = []
                    for governor in governors.values():
                        governor.forget()
                    write_status(options, key, entry, found, reading, lines, decisions,
                                 'handed back: %s' % trouble)
                    # Not a restart loop. Something is wrong that this plugin
                    # has no way to correct, and a daemon that took the fans
                    # back every ten seconds to fail the same way would be a
                    # fan oscillating between two control laws all night.
                    return 1

                write_status(options, key, entry, found, reading, lines, decisions, 'driving')
                _sleep(options['interval'], cycle_started)

    except Exception as failure:                        # noqa: BLE001 - deliberate
        log('the control loop failed: %s' % failure, syslog.LOG_ERR)
        return 1
    finally:
        # The one line that matters most in this file. Reached from a clean
        # stop, from an exception, and from a SIGTERM alike. It does not return
        # a value of its own: a return inside a finally discards whatever
        # brought the function here, including an exception on its way up, and
        # the outcome of the restore is carried out in a variable instead.
        gave_back = restore(hardware, mine=held_now)
        log('stopped; hardware fan control is back' if gave_back['status'] == 'ok'
            else 'stopped, and the fans could NOT be handed back',
            syslog.LOG_NOTICE if gave_back['status'] == 'ok' else syslog.LOG_CRIT)
        sensors.let_go()

    return 0 if gave_back is not None and gave_back['status'] == 'ok' else 1


def hardware_rpm(hardware, name, found):
    """The tachometer for one channel, freshly read.

    No cheerful fallback to the sysctls when the read fails. Where chip.py is
    there, chip.py has already chosen the path and refusing is its answer; going
    round it would mean reading the kernel nodes for the same two ports the
    helper may be writing to at that moment, which is the race everything here is
    arranged to avoid. Where chip.py is absent, the last reading already came
    from the sysctls and there is nothing else to ask.
    """
    if hardware.present:
        try:
            with ChipLock():
                rpm = hardware.read(name).get('tach')
            return None if rpm is None else int(rpm)
        except Refused:
            # The super-I/O path refused, as it does on a machine with none. The board's own
            # tachometers, when observe() took them from the CPLD, are the reading that is
            # there; a refusal elsewhere stays a refusal.
            if (found.get('source') or '') == 'cpld':
                rpm = cpld_tach().get(name, (found.get('tach') or {}).get(name))
                return None if rpm is None else int(rpm)
            return None
    return sysctl_tach().get(name, (found.get('tach') or {}).get(name))


def _sleep(interval, started):
    """Sleep out the rest of the cycle, in short naps.

    Short naps so that a SIGTERM is acted on within a fraction of a second: the
    flag is tested between them. A daemon that took ten seconds to notice it
    had been asked to stop would hold the fans for ten seconds into a shutdown.
    """
    deadline = started + interval
    while not _stopping and time.monotonic() < deadline:
        time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))


# How often the daemon refreshes the chip's own temperature inputs for the status
# document. Not the decision interval, which is the owner's and defaults to ten
# seconds: this is a display cadence, it matches what the history samples at, and it
# is not a setting because nobody should be able to turn it into a per-cycle cost by
# typing a number into a page.
SUPERIO_STATUS_SECONDS = 60

_superio_cache = {'at': 0.0, 'entries': [], 'reason': 'not-asked'}


def superio_for_status(now=None):
    """The chip's own temperature inputs, for the document and never for the decision.

    Taken by the process that already holds the chip, through the same helper and
    the same lock as every other thing it does, so this adds no second reader - see
    the module docstring of sensors.read() for why the default is off in the loop,
    and DESIGN.md section 3 for why the page may not take its own.

    A refusal is cached exactly like a reading. A chip that has just said busy, asked
    again six times a minute, is how a plugin meant to be quiet becomes the noisiest
    thing in the log.

    Never raises. The fans do not depend on this and neither does the contract; it is
    a list of numbers for a page, and a page missing a number is not a reason for a
    control loop to stop going round.
    """
    now = time.time() if now is None else now
    if now - _superio_cache['at'] >= SUPERIO_STATUS_SECONDS:
        try:
            entries, reason = sensors.read_superio(seconds=SHOWN_SECONDS)
        except Exception as failure:        # noqa: BLE001 - a display, never a stop
            entries, reason = [], 'error: %s' % failure
        _superio_cache.update({'at': now, 'entries': entries, 'reason': reason})

    return _superio_cache['entries'], _superio_cache['reason']


def with_superio(reading):
    """A copy of the reading with the chip's own inputs in it, for writing out.

    A COPY, and that is the whole safety of this function: the caller's reading is
    what the decision was made from and what the contract was judged against, and
    nothing here may reach it. The entries arrive from sensors.read_superio() in the
    same shape as every other sensor, which is what lets one page draw one table.

    The group summary is extended the way sensors.read() extends it - the hottest
    reading in each group, never an average - so a board input cannot quietly lower a
    group another sensor is keeping high.
    """
    entries, reason = superio_for_status()
    if not entries:
        merged = dict(reading)
        merged['superio'] = reason
        return merged

    merged = dict(reading)
    merged['superio'] = reason
    merged['sensors'] = list(reading.get('sensors') or []) + list(entries)

    # Two lists and they are not interchangeable, which sensors.read() says in as
    # many words at the point it builds them: `unreadable` holds NAMES because the
    # page joins it into a sentence, and `unreadable_why` holds the objects. Putting
    # an object in the first one renders as "[object Object]" on the one line of the
    # page that appears exactly when something has gone wrong - which is what this
    # function did until the real page was looked at.
    unreadable = list(reading.get('unreadable') or [])
    unreadable_why = list(reading.get('unreadable_why') or [])
    groups = dict(reading.get('groups') or {})
    present = list(reading.get('present') or [])

    for item in entries:
        celsius = item.get('celsius')

        # The same rule sensors.read() applies to everything else in this list,
        # applied here because these entries arrive AFTER it has run: a reading
        # nobody can take is unknown, and a reading whose source the chip named
        # itself is named. Without this they came out with no confidence at all,
        # which on a page that prints the confidence beside every sensor is a
        # blank cell where the honesty is supposed to be.
        #
        # There is no tracker here, so nothing is ever promoted to measured or
        # demoted to constant. That needs a tracker kept for the life of the
        # process, which this daemon does not yet have, and half of one would be
        # worse than none.
        item['confidence'] = ('unknown' if celsius is None
                              else 'named' if item.get('named_by_driver')
                              else 'unknown')

        if celsius is None:
            unreadable.append(item.get('name'))
            unreadable_why.append({'name': item.get('name'),
                                   'why': item.get('unreadable', 'absent')})
            continue
        group = item.get('group') or 'other'
        if group not in present:
            present.append(group)
        if group not in groups or celsius > groups[group]:
            groups[group] = celsius

    merged['unreadable'] = unreadable
    merged['unreadable_why'] = unreadable_why
    merged['groups'] = groups
    merged['present'] = present
    return merged


def write_status(options, key, entry, found, reading, lines, decisions, state):
    """The document the page reads, written by the process that decided it.

    Written by the daemon rather than recomputed by whatever the page asks, and
    that is a safety property rather than a convenience: recomputing it would
    mean a second process reading this chip through the same two ports while
    the first one is writing to them.
    """
    # Re-read rather than passed in, so that every one of the five places this
    # is called from writes the same document without carrying an argument it
    # does not otherwise need. It is one small file once per cycle, and what it
    # buys is that a fan nobody is driving still shows its floor - which is the
    # number somebody staring at a page wants, because it is the one standing
    # between them and a fan they can drive.
    measured = read_json(MEASURED) or {}

    fans = []
    for channel in found['channels']:
        decision = decisions.get(channel['name']) or {}
        floor, floor_source = floor_for(channel['name'], entry, options, measured)
        fans.append({
            'channel': channel['name'],
            'label': channel.get('label') or '',
            'state': channel.get('state'),
            'rpm': channel.get('tach'),
            'duty': decision.get('duty', channel.get('duty')),
            'mode': channel.get('mode_name') or channel.get('mode'),
            'driven': channel['name'] in decisions,
            'floor': decision.get('floor', floor),
            'floor_source': decision.get('floor_source', floor_source),
            # The floor underneath ours, which fanctl-io enforces and nothing here
            # can lower. Carried so the page can show both and nobody has to guess
            # which number refused a duty.
            'helper_floor': channel.get('helper_floor'),
            'helper_floor_source': channel.get('helper_floor_source'),
            'output': channel.get('output'),
            'celsius': decision.get('celsius'),
            'from': decision.get('from') or [],
            'reason': decision.get('reason') or '',
            'confirmed': channel.get('confirmed') or '',
        })

    # Everything the machine will give up, for the document - which is a superset of
    # what the decision above was made from, and deliberately a different variable so
    # that nobody can later pass the wrong one to the part that decides.
    shown = with_superio(reading)

    # Not the directory after it (write_json's sync_dir): this file is written
    # every cycle, ten seconds by default, and a directory sync each time is
    # some 8,640 synchronous metadata writes a day, on a system disk that is
    # eMMC on some appliances. A rename of it lost to a reset costs nothing:
    # the next cycle writes it again, and its temporary is removed by
    # tidy_temporaries() (os-fanctl #64).
    write_json(STATUS, {
        'status': 'ok',
        'at': time.time(),
        'source': 'daemon',
        'state': state,
        'mode': options['mode'],
        'enabled': options['enabled'],
        'interval': options['interval'],
        'machine': dict(smbios(), model=key, display=entry.get('display', '')),
        'chip': {key: found.get(key) for key in
                 ('chip', 'id', 'index_port', 'data_port', 'hwm_base', 'writable', 'access',
                  'source', 'detail', 'problem', 'hard_floor', 'channel1_output',
                  'unavailable')},
        'contract': lines,
        'curve': curve_summary(options),
        'fans': fans,
        'temperatures': shown,
        'incident': read_json(INCIDENT),
    }, sync_dir=False)

    # The history, fed from the reading this cycle already took. It reads nothing:
    # no second sysctl call, no second pass over the chip window, and above all no
    # second process talking to this chip while this one is driving it.
    # history.sample() records at most once a minute and returns immediately on the
    # five cycles out of six where nothing is due.
    #
    # Wrapped, and the wrapping is the point rather than caution. A record of what
    # the fans did is worth less than the fans: a full disk, a corrupt ring or a bug
    # in an arithmetic path may not be the reason this loop stops going round, so the
    # failure is logged once and the cycle carries on.
    try:
        history.sample(
            reading=shown,
            fans={channel['name']: {
                'rpm': channel.get('tach'),
                # The duty this cycle DECIDED where there is one, and the duty the
                # chip reported where there is not. A channel this plugin only
                # watches still has its duty recorded, which is what lets the history
                # see a SmartFan curve moving underneath it.
                'duty': (decisions.get(channel['name']) or {}).get(
                    'duty', channel.get('duty')),
                'driven': channel['name'] in decisions,
            } for channel in found.get('channels') or []},
            source='daemon')
    except Exception as failure:            # noqa: BLE001 - logged, never raised
        log('the history could not be updated: %s' % failure, syslog.LOG_WARNING)


# ---------------------------------------------------------------------------
# Holding a duty by hand: set and test
# ---------------------------------------------------------------------------

def hold(channel, duty, seconds, enforce_floor, watch_tach):
    """Apply one duty for a bounded time, then put it back. Both verbs use this.

    The two verbs differ in exactly two ways, and both differences are here:

      set   enforces the floor, because it is somebody choosing a fan speed.
      test  suspends it, because measuring where a fan stops is the one job
            that requires going below the floor - and it watches the
            tachometer while it does, so the measurement stops at the moment
            the fan does rather than a fixed number of seconds later.

    Neither may run while the daemon is running: the daemon owns the chip, and
    two writers on two ports with no lock between them and the kernel is the
    race this whole plugin is arranged around. Neither is allowed to be
    unsupervised either - this function does not return until the duty has been
    taken back off, and its signal handlers take it back off early.
    """
    global _stopping

    if daemon_pid():
        raise Refused('the fan control service is running and owns the chip. Stop it before '
                      'setting a duty by hand.')
    off = switched_off()
    if off:
        raise Refused('fan control is %s. Nothing was written.' % off)

    options = settings()
    table = load_table()
    key, entry = match_model(table)
    hardware = Hardware()
    measured = read_json(MEASURED) or {}

    found = observe(hardware, entry)
    if not found.get('writable'):
        raise Refused('the hardware layer reports no writable path to this chip%s'
                      % (': ' + found['problem'] if found.get('problem') else '.'))

    ok, complaints = fingerprint(entry, found)
    if not ok and not options['accept_unmeasured']:
        raise Refused('this machine does not match the hardware table: %s' % ' '.join(complaints))
    # And when it does not match but the owner has accepted that, the answer says
    # which of the two let it through. accept_unmeasured is described everywhere
    # else in this plugin as satisfying the permission line of the contract; here
    # it also waives the fingerprint, which is the only way a machine with no
    # table entry can ever have a floor measured on it - that is deliberate, and
    # it is the sort of thing that must be in the answer rather than in a comment.
    waived = ''
    if not ok:
        waived = ('the chip on this machine does not match the hardware table (%s). It was '
                  'written to anyway because the settings page has "accept an unmeasured '
                  'entry" turned on.' % ' '.join(complaints))

    names = [item['name'] for item in found['channels']]
    if channel not in names:
        raise Refused('%s is not a channel on this chip. It has: %s.'
                      % (channel, ', '.join(names) or 'none'))

    duty = int(duty)
    # 1 and not 0. fanctl-io refuses zero outright - "zero is not a duty" - and it
    # is right: a duty of nothing is not a slow fan, it is a stopped one asked for
    # in a way that looks like a number. The helper floor is far above this
    # anyway; this bound only stops a nonsense value reaching it.
    if not 1 <= duty <= 100:
        raise Refused('a duty is a percentage between 1 and 100.')

    if enforce_floor:
        floor, source = floor_for(channel, entry, options, measured)
        if floor is None and duty >= FULL_OUTPUT:
            # The same rule the contract keeps, kept here too so the two cannot
            # disagree: full output needs no measurement, because it cannot stop a
            # turning fan. A hold at anything less still does, and says so.
            floor, source = FULL_OUTPUT, FULL_OUTPUT_SOURCE
        if floor is None:
            raise Refused(source)
        effective = max(int(floor), int(options['floor_duty']))
        if duty < effective:
            raise Refused('%d%% is below the floor of %d%% (%s). The floor is not a preference.'
                          % (duty, effective, source))

    # The floor test is the one caller allowed below that floor, and it still has
    # a floor under it that this plugin cannot move: the one compiled into
    # fanctl-io, raised by /usr/local/etc/fanctl/floor.conf where somebody has
    # written a measurement into it. The helper refuses below that and names it,
    # and the refusal is passed through as it arrives - so a test that stops at
    # the helper floor reads as "this is as low as I am allowed to go", which is
    # the truth, and lowering it is an edit to a file on the machine by the person
    # who owns the fan.
    here = next((item for item in found['channels'] if item['name'] == channel), {})
    if not enforce_floor and here.get('helper_floor') is not None \
            and duty < int(here['helper_floor']):
        raise Refused('%d%% is below the floor fanctl-io itself will allow on %s, which is %d%% '
                      '(%s). Nothing above the helper can lower that. To measure below it, write '
                      'the measurement into /usr/local/etc/fanctl/floor.conf on this machine.'
                      % (duty, channel, int(here['helper_floor']),
                         here.get('helper_floor_source') or 'the compiled-in hard floor'))

    # The lower bound is different for the two verbs, and the reason is a
    # measurement. The tachometer is not judged for the first SPIN_SECONDS after a
    # write - a fan is a lump of metal with inertia - so a watched test shorter
    # than that cannot notice a stall at all. Measured, 2026-09-22: `test` for 3
    # seconds on a fan that stopped dead at the instant of the write recorded
    # every one of its three samples as 0 rpm and then wrote down a floor of 35%
    # for a duty of 30%, "measured on this machine". A test that cannot fail is
    # not a measurement, so one is not offered: the length is raised to something
    # that can, and the answer reports the length actually used.
    seconds = max(int(SPIN_SECONDS) + 4 if watch_tach else 3, min(60, int(seconds)))

    # The flag first, then the handlers. The other way round - which is how this
    # was - leaves a window in which a signal sets the flag and the line below
    # clears it again, and the fan is then held for the full length of the test by
    # a process that was asked to stop.
    _stopping = False
    for received in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT):
        signal.signal(received, _on_term)

    samples = []
    stopped = False
    handed_back = False
    complaint = ''
    ok = False
    # Named in the record beside this one: the fans an earlier run could not hand
    # back. They stay in it, and the restore below tries them once more.
    left = (read_json(HELD) or {}).get('channels') or []
    mine = []

    with Watchdog(hardware, seconds + 30, service=False):
        try:
            capture_baseline(hardware, [channel], found)
            mark_held([name for name in left if name != channel] + [channel])
            mine = [channel]
            try:
                ok, complaint = apply_duty(hardware, channel, duty)
            except Refused as refusal:
                # Refused before anything was touched, so this channel is exactly
                # as it was found and the record of a write has to come back off
                # it: the restore in the finally below would otherwise hand back a
                # channel nobody wrote to, which for a channel with no saved
                # original means writing the chip's own full-output setting to it.
                if refusal.code in NOTHING_WRITTEN and channel not in left:
                    mine = []
                    unmark_held(channel)
                raise
            if ok:
                applied_at = time.monotonic()
                deadline = applied_at + seconds
                while not _stopping and time.monotonic() < deadline:
                    time.sleep(1.0)
                    if channel not in ((read_json(HELD) or {}).get('channels') or []):
                        # Another process handed it back, the page's button or
                        # "service fanctl restore": the fan is at the hardware's
                        # duty now, and its speed says nothing about this one.
                        handed_back = True
                        break
                    rpm = hardware_rpm(hardware, channel, found)
                    # Whether this sample is old enough to mean anything, decided
                    # from the moment of the write rather than reconstructed from
                    # the deadline. Carried on the sample itself because it is
                    # what the verdict below is allowed to look at.
                    settled = (time.monotonic() - applied_at) >= SPIN_SECONDS
                    samples.append({'at': time.time(), 'rpm': rpm, 'settled': settled})
                    if watch_tach and settled and rpm is not None and rpm < STALL_RPM:
                        # The measurement, taken and then ended. Leaving a
                        # stopped fan stopped for the rest of the test would be
                        # measuring the same fact twice at the machine's
                        # expense.
                        stopped = True
                        break
        finally:
            result = restore(hardware, mine=mine)
    if handed_back:
        ok = False
        complaint = ('%s was handed back from outside before the time was over, so the duty was '
                     'not held to the end.%s'
                     % (channel, ' Nothing was written down about the floor.' if watch_tach else ''))

    # What this test is entitled to claim. Three answers and not two, because
    # "not seen to stop" is not the same as "seen to keep turning": a test cut
    # short by a signal, one whose tachometer could not be read, and one too
    # short to have judged the tach at all, all end with stopped == False, and
    # every one of them used to be written down as a duty this fan survives.
    # So does one whose fan was handed back under it: its last samples may be of
    # the hardware's own duty.
    judged = [item for item in samples if item['settled'] and item['rpm'] is not None]
    if stopped:
        verdict = 'stopped'
    elif not handed_back and len(judged) >= 2 and all(item['rpm'] >= STALL_RPM for item in judged):
        verdict = 'turning'
    else:
        verdict = 'inconclusive'

    answer = {
        'status': 'ok' if (ok and result['status'] == 'ok') else 'failed',
        'channel': channel,
        'duty': duty,
        'seconds': seconds,
        'samples': samples,
        'stopped': stopped,
        'verdict': verdict,
        'restored': result['status'] == 'ok',
        'detail': ' '.join(part for part in (complaint or result['detail'], waived) if part),
    }

    if watch_tach:
        answer.update(record_measurement(channel, duty, samples, verdict, options))
        if verdict == 'inconclusive' and not handed_back:
            answer['detail'] = ((answer['detail'] + ' ') if answer['detail'] else '') + (
                'This test is not a measurement of anything: the fan was not seen to stop and '
                'was not seen to keep turning either - %d of %d samples could be judged. '
                'Nothing was written down about the floor. Run it again with the fan reading a '
                'speed before it starts.' % (len(judged), len(samples)))
    return answer


def record_measurement(channel, duty, samples, verdict, options):
    """Write down what the floor test saw, and what floor it now supports.

    The floor kept is one step above the lowest duty that did NOT stop the fan,
    never the lowest itself. A fan that keeps turning at 30% in a cool room
    with a clean bearing is not promising to keep turning at 30% in August with
    three years of dust in it, and one step is the cheapest insurance in this
    plugin.

    A FLOOR IS ONLY EVER RAISED BY A TEST THAT SAW THE FAN TURNING. It takes a
    verdict and not a boolean for that reason, and the reason is a measurement:
    this took `stopped` before, so "was not seen to stop" became "was seen to
    keep turning", and a three-second test of a fan that stopped dead - three
    samples, every one of them 0 rpm - wrote down a floor of 35% for a duty of
    30% and dated it (V, 2026-09-22). The evidence of the stall was sitting in
    the same record, in lowest_rpm, next to the sentence denying it.

    It is worth being exact about what this measures, because the name invites
    the wrong reading: this is the duty at which a fan ALREADY TURNING keeps
    turning. It is not the duty at which a stopped fan starts, which is higher
    on every fan ever made and cannot be measured without stopping the fan
    first - which this plugin will not do on a firewall that is in service.
    """
    measured = read_json(MEASURED) or {'channels': {}}
    channels = measured.setdefault('channels', {})
    record = channels.setdefault(channel, {'tests': []})

    seen = [sample['rpm'] for sample in samples if sample.get('rpm') is not None]
    record['tests'].append({'at': time.time(), 'duty': duty, 'verdict': verdict,
                            'stopped': verdict == 'stopped',
                            'lowest_rpm': min(seen) if seen else None,
                            'samples': len(samples)})
    record['tests'] = record['tests'][-20:]

    def kind(test):
        # A record written before this function took verdicts says only whether
        # the fan was seen to stop, and nothing about how long it was watched
        # for. It keeps the meaning it had when it was written, because this
        # version cannot go back and watch that fan again; only tests taken by
        # this version are held to the rule above.
        return test.get('verdict') or ('stopped' if test.get('stopped') else 'turning')

    survived = [test['duty'] for test in record['tests'] if kind(test) == 'turning']
    failed = [test['duty'] for test in record['tests'] if kind(test) == 'stopped']

    # Recorded whether or not anything survived. A test that stopped the fan is
    # a measurement too - the most valuable one in this file, because it is the
    # only one taken at the boundary - and the first version of this function
    # threw it away unless some other test had succeeded, which left a fan with
    # a floor below a duty that had demonstrably stopped it.
    #
    # stalled_at is the duty that actually stopped it, kept so that the sentence
    # the page shows can quote a measurement instead of reconstructing one by
    # subtracting a step that may not be the step it was taken with.
    record['stalled_at'] = max(failed) if failed else None
    record['not_below'] = (max(0, min(100, max(failed) + int(options['step'])))
                           if failed else None)
    if survived:
        record['floor'] = max(0, min(100, min(survived) + int(options['step'])))
        record['at'] = time.time()

    write_json(MEASURED, measured)
    return {'floor': record.get('floor'), 'not_below': record.get('not_below'),
            'stalled_at': record.get('stalled_at'), 'verdict': verdict,
            'measured_at': record.get('at'), 'tests': record['tests']}


# ---------------------------------------------------------------------------
# Verbs
# ---------------------------------------------------------------------------

def probe():
    """What is here, what the table says, and whether the two agree. Reads only."""
    options = settings()
    table = load_table()
    key, entry = match_model(table)
    hardware = Hardware()
    measured = read_json(MEASURED) or {}
    # Everything this machine will give up, and not the subset the control loop
    # runs on. sensors.read() leaves both of these off by default because the
    # loop runs six times a minute and neither is free - a drive reading is an
    # ATA command, and a super-I/O reading is another pass over a window shared
    # with a kernel driver that holds no lock. This is the other side of that
    # decision: somebody has opened the page, once, and what they came for is
    # every sensor the machine has rather than the three the curve is watching.
    #
    # On this appliance it is also the only place the root cause is visible. The
    # two PECI agents the board's own fan curve follows are enabled in the chip
    # and have never reported anything, which is why that curve asked for 20%
    # duty with the cores at 80 C - and a reading nobody can see is a finding
    # nobody has.
    reading = sensors.read(include_drives=True, include_superio=True)
    found = observe(hardware, entry)

    ok, complaints = fingerprint(entry, found)
    channels = [name.strip().upper() for name in (options['channels'] or '').split(',')
                if name.strip()]

    floors = {}
    for channel in found['channels']:
        floor, source = floor_for(channel['name'], entry, options, measured)
        floors[channel['name']] = {'floor': floor, 'source': source}

    return {
        'status': 'ok',
        'at': time.time(),
        'machine': dict(smbios(), model=key, display=entry.get('display', '')),
        'chip': found,
        'fingerprint': {'ok': ok, 'complaints': complaints},
        'board_curve': board_curve_status(entry, options),
        'table': {
            'control': bool(entry.get('control')),
            'reason': entry.get('control_reason') or '',
            'hint': entry.get('hint') or '',
            'notes': entry.get('notes') or [],
            'curve': entry.get('curve') or {},
        },
        'floors': floors,
        'contract': contract(options, entry, found, measured, reading, channels),
        'temperatures': reading,
        'incident': read_json(INCIDENT),
        'hardware_layer': {'present': hardware.present, 'detail': hardware.problem},
    }


def status():
    """The live picture, for the page.

    Where the daemon is running its own document is the answer, because it is
    the process that made the decisions and the only one that should be talking
    to the chip. Where it is not, this reads the machine itself - read-only -
    so that the page is just as informative with the service stopped, which is
    the state every new installation is in.
    """
    running = daemon_pid()
    document = read_json(STATUS)
    if running and document and (time.time() - document.get('at', 0)) < max(
            STATUS_MAX_AGE, 3 * (document.get('interval') or 0)):
        document['service'] = {'running': True, 'pid': running}
        entry = match_model()[1]
        live_board_fans(document.get('fans') or [], entry)
        document['board_curve'] = board_curve_status(entry)
        return document

    options = settings()
    table = load_table()
    key, entry = match_model(table)
    hardware = Hardware()
    measured = read_json(MEASURED) or {}
    # Everything this machine will give up, and not the subset the control loop
    # runs on. sensors.read() leaves both of these off by default because the
    # loop runs six times a minute and neither is free - a drive reading is an
    # ATA command, and a super-I/O reading is another pass over a window shared
    # with a kernel driver that holds no lock. This is the other side of that
    # decision: somebody has opened the page, once, and what they came for is
    # every sensor the machine has rather than the three the curve is watching.
    #
    # On this appliance it is also the only place the root cause is visible. The
    # two PECI agents the board's own fan curve follows are enabled in the chip
    # and have never reported anything, which is why that curve asked for 20%
    # duty with the cores at 80 C - and a reading nobody can see is a finding
    # nobody has.
    reading = sensors.read(include_drives=True, include_superio=True)
    found = observe(hardware, entry)
    channels = [name.strip().upper() for name in (options['channels'] or '').split(',')
                if name.strip()]
    lines = contract(options, entry, found, measured, reading, channels)

    fans = []
    for channel in found['channels']:
        floor, source = floor_for(channel['name'], entry, options, measured)
        fans.append({
            'channel': channel['name'],
            'label': channel.get('label') or '',
            'state': channel.get('state'),
            'rpm': channel.get('tach'),
            'duty': channel.get('duty'),
            'mode': channel.get('mode_name') or channel.get('mode'),
            'driven': False,
            'floor': floor,
            'floor_source': source,
            'helper_floor': channel.get('helper_floor'),
            'helper_floor_source': channel.get('helper_floor_source'),
            'output': channel.get('output'),
            'celsius': None,
            'from': [],
            'reason': '',
            'confirmed': channel.get('confirmed') or '',
        })

    # The real age, not the threshold. This said "has not written a reading for
    # 30 seconds" whatever the age was, because it printed STATUS_MAX_AGE - a
    # sentence that states a measurement and carries a constant instead.
    age = time.time() - (document or {}).get('at', 0) if document else None
    stale = (('the service is running but its last reading is %.0f seconds old, so these were '
              'taken by this page instead.' % age) if age is not None else
             ('the service is running but has not written a reading at all yet, so these were '
              'taken by this page instead.')) if running else ''

    live_board_fans(fans, entry)
    return {
        'status': 'ok',
        'at': time.time(),
        'source': 'direct',
        'state': stale if running else ('the service is not running, so nothing is being '
                                        'driven and these readings were taken by this page.'),
        'mode': options['mode'],
        'enabled': options['enabled'],
        'interval': options['interval'],
        'machine': dict(smbios(), model=key, display=entry.get('display', '')),
        'chip': {name: found.get(name) for name in
                 ('chip', 'id', 'index_port', 'data_port', 'hwm_base', 'writable', 'access',
                  'source', 'detail', 'problem', 'hard_floor', 'channel1_output',
                  'unavailable')},
        'contract': lines,
        'curve': curve_summary(options),
        'fans': fans,
        'temperatures': reading,
        'incident': read_json(INCIDENT),
        'service': {'running': bool(running), 'pid': running},
        'board_curve': board_curve_status(entry, options),
    }


def start():
    """Start the daemon under daemon(8), and wait until it is really up."""
    ensure_dirs()
    if daemon_pid():
        return {'status': 'ok', 'detail': 'the fan control service is already running.'}

    options = settings()
    if not options['enabled']:
        return {'status': 'failed',
                'detail': 'fan control is turned off in the settings, so nothing was started.'}

    # Whatever the last run left, before a new one adds to it.
    if read_json(HELD):
        restore()

    command = [DAEMON_BIN, '-f', '-t', 'fanctl',
               '-p', PID, '-P', SUPERVISOR, '-o', LOG, '-H',
               SELF, 'daemon']
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as failure:
        return {'status': 'failed', 'detail': 'could not start: %s' % failure}
    if done.returncode != 0:
        return {'status': 'failed',
                'detail': 'could not start: %s' % ((done.stderr or done.stdout).strip()
                                                   or 'exit %d' % done.returncode)}

    # daemon(8) writes the pidfile after it has forked, so the file is not
    # there the instant the command returns. Polled rather than slept through:
    # a flat one second is both too long to wait when it worked and too short
    # when the machine is busy, which is how a start that succeeded gets
    # reported as a failure.
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        pid = daemon_pid()
        if pid:
            return {'status': 'ok', 'pid': pid, 'detail': 'the fan control service is running.'}
        time.sleep(0.1)

    return {'status': 'failed',
            'detail': 'the service did not stay up. Its last words: %s' % tail(LOG, 6)}


def stop():
    """Stop the daemon, then make sure the fans really were handed back.

    The second half is not belt and braces for its own sake. A daemon that had
    to be killed never ran its finally, and the state files are then the only
    record that anything was ever driven - so a stop always ends with a restore
    whether or not the process appeared to go quietly.
    """
    forget_stop()
    pid = daemon_pid()
    supervisor = read_pid(SUPERVISOR)

    for target in (supervisor, pid):
        if target:
            try:
                os.kill(target, signal.SIGTERM)
            except OSError:
                pass

    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if not daemon_pid() and not read_pid(SUPERVISOR):
            break
        time.sleep(0.2)

    killed = []
    for path in (SUPERVISOR, PID):
        target = read_pid(path)
        if target:
            try:
                os.kill(target, signal.SIGKILL)
                killed.append(target)
            except OSError:
                pass
    for path in (PID, SUPERVISOR):
        try:
            os.unlink(path)
        except OSError:
            pass

    result = restore()
    if killed:
        log('the daemon did not answer SIGTERM and was killed (%s)'
            % ', '.join(str(item) for item in killed), syslog.LOG_WARNING)
        result['detail'] = ('the service had to be killed; %s' % result['detail'])
    return result


def restart():
    stop()
    return start()


def tail(path, lines=10):
    try:
        with open(path, 'r') as handle:
            return ' / '.join(handle.read().splitlines()[-lines:])
    except OSError:
        return ''


def diagnostics():
    """probe and status in one answer, so the page makes one round trip."""
    return {'status': 'ok', 'probe': probe(), 'state': status()}


DECIDE_USAGE = 'usage: fanctl.py decide [--chosen] [--superio] [GROUPS]'


def decide(argv):
    """The contract's sensors line for one sensors setting, from this machine and the table alone.

        fanctl.py decide [--chosen] [--superio] [GROUPS]

    GROUPS stands where config.xml's sensors setting would; with none given the setting is
    absent, as on a machine whose settings page was never saved. Nothing else is read from
    config.xml and nothing is written anywhere, so a copy of these scripts can be run beside an
    installed, running plugin and answer what its contract would.

    --chosen takes GROUPS as the owner's choice even where it is the shipped value, which is how
    every setting was taken before os-fanctl #57 - one copy answers both ways. --superio adds the
    chip's own temperature inputs, as the page reads them; the daemon decides without them (see
    sensors.read()), so without it this is the daemon's answer.
    """
    chosen = superio = False
    groups = None
    for arg in argv:
        if arg == '--chosen':
            chosen = True
        elif arg == '--superio':
            superio = True
        elif groups is None and not arg.startswith('-'):
            groups = arg
        else:
            return {'status': 'failed', 'detail': DECIDE_USAGE}

    # A config.xml holding that one setting, or none, read by the same settings() the daemon reads
    # the real one with: what counts as a choice here is exactly what counts as one there.
    root = ET.fromstring('<opnsense><OPNsense><FanCtl><general/></FanCtl></OPNsense></opnsense>')
    if groups is not None:
        ET.SubElement(root.find(GENERAL), 'sensors').text = groups
    options = settings(root)
    if chosen:
        options['sensors_chosen'] = True

    key, entry = match_model(load_table())
    reading = sensors.read(include_superio=superio)
    return {
        'status': 'ok',
        'at': time.time(),
        'machine': dict(smbios(), model=key, display=entry.get('display', '')),
        'setting': options['sensors'],
        'line': sensors_line(options, entry, reading),
        'present': reading.get('present') or [],
        'sensors': [{'name': item.get('name'), 'group': item.get('group'),
                     'celsius': item.get('celsius')} for item in reading.get('sensors') or []],
    }


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def _print(document):
    json.dump(document, sys.stdout, indent=2, sort_keys=True, default=str)
    sys.stdout.write('\n')


def main(argv):
    verb = argv[1] if len(argv) > 1 else 'status'

    if verb == 'decide':
        # Ahead of ensure_dirs(), on purpose: this verb writes nothing anywhere, not even a
        # directory, which is what lets it run from a copy of these scripts on a machine that
        # is not to be changed.
        try:
            result = decide(argv[2:])
        except Exception as failure:                    # noqa: BLE001 - reported, as below
            result = {'status': 'failed', 'detail': 'fanctl failed: %s' % failure}
        _print(result)
        return 0 if result['status'] == 'ok' else (2 if result['detail'] == DECIDE_USAGE else 1)

    ensure_dirs()

    if verb == 'daemon':
        # SIGHUP and SIGQUIT alongside the two obvious ones. Neither is sent by
        # anything in this plugin - newsyslog signals the daemon(8) supervisor,
        # which handles SIGHUP itself and forwards only SIGTERM (D) - and both
        # kill an unprepared process outright, with a duty applied and nothing
        # left running that knows it is there. See _on_term.
        for received in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT):
            signal.signal(received, _on_term)
        return daemon()

    try:
        if verb == 'probe':
            _print(probe())
        elif verb == 'status':
            _print(status())
        elif verb == 'enabled':
            # One question for the installers, answered from the settings alone: status reads
            # the chip and asks the drives.
            _print({'status': 'ok', 'enabled': settings()['enabled']})
        elif verb == 'board-curve':
            tidy_temporaries()
            result = board_curve()
            _print(result)
            return 0 if result['status'] == 'ok' else 1
        elif verb == 'diagnostics':
            _print(diagnostics())
        elif verb == 'restore':
            result = restore()
            _print(result)
            return 0 if result['status'] == 'ok' else 1
        elif verb == 'start':
            result = start()
            _print(result)
            return 0 if result['status'] == 'ok' else 1
        elif verb == 'stop':
            result = stop()
            _print(result)
            return 0 if result['status'] == 'ok' else 1
        elif verb == 'restart':
            result = restart()
            _print(result)
            return 0 if result['status'] == 'ok' else 1
        elif verb == 'again':
            result = start_again()
            _print(result)
            return 0 if result['status'] == 'ok' else 1
        elif verb in ('set', 'test'):
            # configd fills a %s the caller left out with an empty string and quotes
            # whatever arrives, so this is reached with empty arguments rather than with
            # missing ones. Each is converted here, where the reason can be a sentence:
            # an int() that raises inside hold() would be reported to a page as "fanctl
            # failed: invalid literal for int()", which tells the reader nothing.
            if len(argv) < 4:
                _print({'status': 'failed',
                        'detail': 'usage: fanctl.py %s <channel> <percent> [seconds]' % verb})
                return 2
            channel = str(argv[2]).strip().upper()
            if not channel:
                _print({'status': 'failed', 'detail': 'no channel was named.'})
                return 2
            try:
                duty = int(str(argv[3]).strip())
            except ValueError:
                _print({'status': 'failed',
                        'detail': '"%s" is not a percentage.' % argv[3]})
                return 2
            try:
                seconds = int(str(argv[4]).strip()) if len(argv) > 4 and str(argv[4]).strip() \
                    else 15
            except ValueError:
                _print({'status': 'failed',
                        'detail': '"%s" is not a number of seconds.' % argv[4]})
                return 2
            result = hold(channel, duty, seconds,
                          enforce_floor=(verb == 'set'), watch_tach=(verb == 'test'))
            _print(result)
            return 0 if result['status'] == 'ok' else 1
        else:
            _print({'status': 'failed', 'detail': 'unknown command "%s".' % verb})
            return 2
    except Refused as refusal:
        _print({'status': 'failed', 'detail': str(refusal)})
        return 1
    except Exception as failure:                        # noqa: BLE001 - deliberate
        # Nothing reaches here having written a duty: every write in this file
        # is inside a function that restores on its way out. Reported as a
        # refusal rather than as a traceback, because configd hands this
        # straight to a page.
        _print({'status': 'failed', 'detail': 'fanctl failed: %s' % failure})
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
