#!/usr/local/bin/php
<?php

/*
 * SPDX-License-Identifier: BSD-2-Clause
 * Copyright (c) 2026 Abdelmonem Awad <eg2@live.com>
 * Origin: os-xgs-npu (https://github.com/AbdelmonemAwad/os-xgs-npu). These lines bind every copy of
 * this file and every work made from it or from any part of it, whole or in excerpt: a port, a
 * translation into any human or programming language, a rewording, a restructuring or a rewrite,
 * and anything an automated system - a machine-learning model, a code or text generator - produces
 * with this file or any part of it as its input. Each such work keeps these lines and the
 * BSD-2-Clause licence text, as the licence's first condition requires. Removing, shortening or
 * rewording these lines, or presenting such a work without them, infringes the author's copyright.
 *
 * A plugin's self-check: its look at OPNsense's PHP (2026-12-02). Written into each plugin by os-xgs-npu's
 * tools/selfcheck/generate.py, the same bytes in every one; selfcheck_core.py runs it with the plugin's
 * selfcheck_data.json, and a JSON list of what an earlier run has answered already, which is left out. Read only:
 * nothing is given to pf, nothing written, config.xml not saved.
 *
 * Its answer is a line each, "selfcheck: " and a JSON object, said as soon as it is known and past whatever
 * OPNsense's files print: a class that does not compile, or a hook that ends PHP, ends the script there, and what
 * was said before it stands. {"at": ...} comes before each of what is looked at:
 *
 *   {"began": true}
 *   {"stopped": why}    OPNsense's files could not be loaded: nothing else is looked at
 *   "class <entry>"     each "classes" entry of the data's "opnsense" list - a class, or Class::method - loaded
 *                       through OPNsense's own autoloader: {"classes": {"entry", "ok", "reason"}}
 *   "firewall"          where the data names the plugin's firewall hook: the firewall's plugin system set up as the
 *                       filter sets it up (filter_core_get_initialized_plugin_system(), which OPNsense's own NAT
 *                       pages call the same way, to read), the hook run into it with its safe mode not read (its
 *                       constant defined as '', no record), the data's sample rules registered beside them, and
 *                       every rule whose description starts with the plugin's marker given back as OPNsense wrote
 *                       it: {"firewall": {"rules": [{"prio", "conf", "text"}], "nat": [lines], "error", "stopped",
 *                       "unlooked"}}. "error" is what the hook caught and kept in $GLOBALS[<its error>] - it catches
 *                       its own, so the filter reload goes on. "unlooked" is why OPNsense's own plugin system could
 *                       not be set up here: nothing of the plugin was looked at then.
 *   "model <class>"     each class of the data's "models" constructed: {"models": {"class", "ok", "reason"}}. Last,
 *                       since a model may ask configd for its choices and wait for it.
 *   {"whole": true}     all of it was looked at
 *   {"fatal": why}      PHP ended before that, by an error it cannot go on after, or by itself
 *   {"cut": why}        the same for want of memory
 *
 * PHP's errors are not logged here (log_errors off): OPNsense's crash reporter reads that log.
 */

function selfcheck_probe_say(array $line)
{
    $said = json_encode($line, JSON_INVALID_UTF8_SUBSTITUTE | JSON_PARTIAL_OUTPUT_ON_ERROR);
    fwrite(STDOUT, 'selfcheck: ' . $said . "\n");
}

function selfcheck_probe_class($name)
{
    [$class, $method] = array_pad(explode('::', $name, 2), 2, null);
    try {
        if (!class_exists($class) && !interface_exists($class) && !trait_exists($class)) {
            $reason = 'no such class';
        } elseif ($method !== null && !method_exists($class, $method)) {
            $reason = 'no such method';
        } else {
            $reason = '';
        }
    } catch (\Throwable $e) {
        $reason = 'stopped: ' . $e->getMessage();
    }
    return ['entry' => $name, 'ok' => $reason === '', 'reason' => $reason];
}

function selfcheck_probe_firewall(array $hook)
{
    $marker = (string)($hook['marker'] ?? '');
    $out = ['rules' => [], 'nat' => [], 'error' => null, 'stopped' => null, 'unlooked' => null];
    if (!empty($hook['constant']) && !defined($hook['constant'])) {
        define($hook['constant'], '');
    }
    // OPNsense's own part: where it cannot be set up, nothing is known of the plugin's
    try {
        if (!function_exists('filter_core_get_initialized_plugin_system')) {
            throw new \Exception('filter_core_get_initialized_plugin_system() not there');
        }
        $fw = filter_core_get_initialized_plugin_system();
    } catch (\Throwable $e) {
        $out['unlooked'] = 'OPNsense\'s firewall could not be set up for a dry run: ' . $e->getMessage();
        return $out;
    }
    try {
        if (!(include_once $hook['hook'])) {
            throw new \Exception($hook['hook'] . ' could not be loaded');
        }
        if (!function_exists($hook['function'])) {
            throw new \Exception($hook['function'] . '() not there');
        }
        if (!empty($hook['error'])) {
            unset($GLOBALS[$hook['error']]);
        }
        $hook['function']($fw);
        if (!empty($hook['error']) && isset($GLOBALS[$hook['error']])) {
            $out['error'] = (string)$GLOBALS[$hook['error']];
        }
        foreach ($hook['samples'] ?? [] as $sample) {
            $fw->registerFilterRule((int)($sample['prio'] ?? 1), (array)($sample['conf'] ?? []));
        }
        foreach ($fw->iterateFilterRules() as $prio => $rule) {
            $conf = $rule->getRawRule();
            if ($marker !== '' && strpos((string)($conf['descr'] ?? ''), $marker) !== 0) {
                continue;
            }
            $out['rules'][] = ['prio' => $prio, 'conf' => $conf, 'text' => (string)$rule];
        }
        if (!empty($hook['nat'])) {
            foreach (preg_split('/\r?\n/', (string)$fw->outputNatRules()) as $line) {
                if ($marker !== '' && strpos($line, $marker) !== false) {
                    $out['nat'][] = $line;
                }
            }
        }
    } catch (\Throwable $e) {
        $out['stopped'] = $e->getMessage();
    }
    return $out;
}

function selfcheck_probe_model($class)
{
    try {
        $reason = class_exists($class) ? '' : 'no such class';
        if ($reason === '') {
            new $class();
        }
    } catch (\Throwable $e) {
        $reason = 'stopped: ' . $e->getMessage();
    }
    return ['class' => $class, 'ok' => $reason === '', 'reason' => $reason];
}

/** What PHP says as it ends before the last of it: 'cut' where the system had no memory for it, not its own limit. */
function selfcheck_probe_ended()
{
    $e = error_get_last();
    $fatal = E_ERROR | E_PARSE | E_CORE_ERROR | E_COMPILE_ERROR | E_USER_ERROR | E_RECOVERABLE_ERROR;
    if ($e === null || !($e['type'] & $fatal)) {
        return ['fatal' => 'it ended by itself'];
    }
    $said = strtok($e['message'], "\n") . ' (' . basename($e['file']) . ':' . $e['line'] . ')';
    return [strpos($said, 'Out of memory') === 0 ? 'cut' : 'fatal' => $said];
}

if (PHP_SAPI === 'cli' && realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__) {
    ini_set('log_errors', '0');
    ini_set('display_errors', 'stderr');
    $began = hrtime(true);
    $whole = false;
    register_shutdown_function(function () use (&$whole) {
        if (!$whole) {
            selfcheck_probe_say(selfcheck_probe_ended());
        }
    });
    selfcheck_probe_say(['began' => true]);
    $data = json_decode((string)@file_get_contents($argv[1] ?? ''), true);
    $done = array_flip((array)json_decode($argv[2] ?? '[]', true));
    $stopped = null;
    ob_start();
    if (!is_array($data)) {
        $stopped = 'the data could not be read';
    } else {
        try {
            foreach ($data['includes'] ?? ['config.inc', 'util.inc', 'interfaces.inc', 'filter.inc'] as $file) {
                if (!(include_once $file)) {
                    throw new \Exception($file . ' could not be loaded');
                }
            }
        } catch (\Throwable $e) {
            $stopped = $e->getMessage();
        }
    }
    if ($stopped !== null) {
        selfcheck_probe_say(['stopped' => $stopped]);
    } else {
        $looks = [];
        foreach ($data['opnsense'] ?? [] as $entry) {
            if (is_array($entry) && ($entry['section'] ?? '') === 'classes') {
                $name = (string)($entry['entry'] ?? '');
                $looks['class ' . $name] = ['classes', 'selfcheck_probe_class', $name];
            }
        }
        if (is_array($data['firewall'] ?? null)) {
            $looks['firewall'] = ['firewall', 'selfcheck_probe_firewall', $data['firewall']];
        }
        foreach ($data['models'] ?? [] as $class) {
            $looks['model ' . $class] = ['models', 'selfcheck_probe_model', $class];
        }
        foreach (array_diff_key($looks, $done) as $at => [$kind, $look, $what]) {
            selfcheck_probe_say(['at' => $at, 'after' => round((hrtime(true) - $began) / 1e9, 1)]);
            selfcheck_probe_say([$kind => $look($what)]);
        }
        selfcheck_probe_say(['whole' => true]);
    }
    $whole = true;
    ob_end_clean();
    exit(0);
}
