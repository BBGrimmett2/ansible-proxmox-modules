# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r"""
---
module_utils: _cluster
short_description: Helpers for cluster and task-waiting Proxmox VE modules
description:
  - Validates cluster names and Corosync link options, reads C(/cluster/status)
    and C(/cluster/config/nodes), and waits for cluster tasks while tolerating
    the API outages that creating or joining a cluster causes.
  - Also waits for any task UPID (wait_for_task) and parses PVE list and
    boolean values for modules that compare API state.
author:
  - Steve Fulmer (@stevefulme1)
"""

import re
import time

# PVE validates cluster names with the 'pve-node' format and a 15 character limit.
CLUSTER_NAME_RE = re.compile(r'^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?$')
CLUSTER_NAME_MAX = 15

# Corosync (knet) supports links 0 to 7.
MAX_LINKS = 8

# PVE's 'fingerprint-sha256' format.
FINGERPRINT_RE = re.compile(r'^([A-Fa-f0-9]{2}:){31}[A-Fa-f0-9]{2}$')

POLL_INTERVAL = 3
LOG_TAIL_LINES = 20

# Indirection so unit tests can replace the clock.
_now = time.time
_sleep = time.sleep


def validate_cluster_name(name):
    """Return an error message, or None if PVE would accept the cluster name."""
    if not name or len(name) > CLUSTER_NAME_MAX or not CLUSTER_NAME_RE.match(name):
        return ("cluster_name '{0}' is not a valid Proxmox VE cluster name: use 1 to {1} letters, digits "
                "and hyphens, not starting or ending with a hyphen".format(name, CLUSTER_NAME_MAX))
    return None


def validate_fingerprint(fingerprint):
    if not FINGERPRINT_RE.match(fingerprint or ''):
        return ("fingerprint must be a SHA-256 certificate fingerprint: 32 colon-separated hex "
                "byte pairs (AA:BB:...)")
    return None


def _link_number(key):
    if isinstance(key, int) and not isinstance(key, bool):
        return key
    if isinstance(key, str):
        text = key.strip().lower()
        if text.startswith('link'):
            text = text[4:]
        if text.isdigit():
            return int(text)
    raise ValueError(key)


def normalize_links(value):
    """Turn the 'links' option into {link_number: link_string}.

    Accepts a list (index is the link number, null entries are skipped) or a
    dict keyed by link number (0, '0' or 'link0'). Returns (links, error).
    """
    if isinstance(value, list):
        items = [(i, v) for i, v in enumerate(value) if v is not None]
    elif isinstance(value, dict):
        items = []
        for key, link in value.items():
            try:
                items.append((_link_number(key), link))
            except ValueError:
                return None, "links key '{0}' is not a link number (use 0 to {1} or link0 to link{1})".format(
                    key, MAX_LINKS - 1)
    else:
        return None, 'links must be a list of link addresses or a dict of link number to address'

    links = {}
    for number, link in items:
        if number < 0 or number >= MAX_LINKS:
            return None, 'link{0} is out of range: Corosync supports link0 to link{1}'.format(number, MAX_LINKS - 1)
        if not isinstance(link, str) or not link.strip():
            return None, 'link{0} must be a non-empty address string'.format(number)
        if number in links:
            return None, 'link{0} is given more than once'.format(number)
        links[number] = link.strip()
    if 0 not in links:
        return None, 'links must include link0'
    return links, None


def link_address(link):
    """Return the address part of a PVE link string ('[address=]<addr>[,priority=<n>]')."""
    for part in (link or '').split(','):
        part = part.strip()
        if part.startswith('address='):
            return part[len('address='):].strip().lower()
        if '=' not in part:
            return part.lower()
    return ''


def link_params(links):
    """API parameters (link0=..., link1=...) for normalized links."""
    return dict(('link{0}'.format(n), link) for n, link in links.items())


def link_addresses(links):
    """Return value for normalized links: {'link0': address, ...}."""
    return dict(('link{0}'.format(n), link_address(link)) for n, link in sorted(links.items()))


def config_node_links(config_node):
    """{'link0': ring0_addr, ...} from a /cluster/config/nodes entry."""
    result = {}
    for key, value in (config_node or {}).items():
        match = re.match(r'^ring(\d+)_addr$', key)
        if match:
            result['link' + match.group(1)] = value
    return result


def cluster_entry(status):
    for entry in status:
        if entry.get('type') == 'cluster':
            return entry
    return None


def local_node_entry(status):
    for entry in status:
        if entry.get('type') == 'node' and entry.get('local'):
            return entry
    return None


def node_entries(status):
    return [e for e in status if e.get('type') == 'node']


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def get_cluster_status(api):
    """GET /cluster/status; raise ValueError if the reply is not a list of entries."""
    status = api.cluster.status.get()
    if not isinstance(status, list) or not all(isinstance(e, dict) for e in status):
        raise ValueError('unexpected /cluster/status response: {0!r}'.format(status))
    return status


def get_config_nodes(api):
    nodes = api.cluster.config.nodes.get()
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        raise ValueError('unexpected /cluster/config/nodes response: {0!r}'.format(nodes))
    return nodes


def find_config_node(config_nodes, name):
    for entry in config_nodes or []:
        if entry.get('name') == name or entry.get('node') == name:
            return entry
    return None


def _is_ip(text):
    return ':' in text or re.match(r'^[0-9.]+$', text) is not None


def is_member(hostname, status, config_nodes=None):
    """True if hostname (name, FQDN or address) is a node of the cluster in status."""
    wanted = (hostname or '').strip().lower()
    if not wanted:
        return False
    names = set([wanted])
    if not _is_ip(wanted):
        names.add(wanted.split('.')[0])
    for entry in node_entries(status):
        if (entry.get('name') or '').lower() in names or (entry.get('ip') or '').lower() == wanted:
            return True
    for entry in config_nodes or []:
        if (entry.get('name') or '').lower() in names:
            return True
        if wanted in [str(a).lower() for a in config_node_links(entry).values()]:
            return True
    return False


def upid_node(upid):
    """The node that runs a task, from its UPID (UPID:<node>:<pid>:...)."""
    parts = (upid or '').split(':')
    if len(parts) < 3 or parts[0] != 'UPID':
        raise ValueError('unexpected task id: {0!r}'.format(upid))
    return parts[1]


def task_log_tail(proxmox_module, upid, lines=LOG_TAIL_LINES):
    """The last lines of a task log, or a note why they couldn't be read.

    Reuses the open client, or reconnects if a poll left none; never fails the module.
    """
    try:
        api = getattr(proxmox_module, '_api', None) or proxmox_module.reconnect()
        log = api.nodes(upid_node(upid)).tasks(upid).log.get(start=0, limit=5000)
        return [entry.get('t', '') for entry in log if isinstance(entry, dict)][-lines:]
    except Exception as e:
        return ['(could not read the task log: {0})'.format(e)]


def poll(proxmox_module, deadline, probe, interval=None):
    """Call probe(api) until it returns something other than None, or deadline passes.

    Any exception from probe (or from reconnecting) is treated as a transient
    outage: the client is reopened before the next attempt. Returns
    (result, last_error); result is None on timeout.
    """
    interval = POLL_INTERVAL if interval is None else interval
    api = proxmox_module.get_api()
    last_error = None
    while True:
        if api is not None:
            try:
                result = probe(api)
                if result is not None:
                    return result, None
                last_error = None
            except Exception as e:
                last_error = e
                api = None
        if _now() >= deadline:
            return None, last_error
        _sleep(interval)
        if api is None:
            try:
                api = proxmox_module.reconnect()
            except Exception as e:
                last_error = e


def task_status_probe(upid):
    """A poll() probe that returns the task status once the task has stopped."""
    node = upid_node(upid)

    def probe(api):
        status = api.nodes(node).tasks(upid).status.get()
        if not isinstance(status, dict):
            raise ValueError('unexpected task status response: {0!r}'.format(status))
        if status.get('status') != 'stopped':
            return None
        return status
    return probe


def wait_for_task(proxmox_module, upid, timeout, what, **fail_extra):
    """Wait until a task stops; fail the module unless it ended OK.

    what names the task in messages (for example 'disk move'). On a timeout or
    a failed task the module fails with the UPID, the exit status and the tail
    of the task log; fail_extra is added to that result. Returns the final
    task status.
    """
    module = proxmox_module.module
    extra = dict(fail_extra)
    extra['upid'] = upid
    try:
        probe = task_status_probe(upid)
    except ValueError as e:
        module.fail_json(msg='The {0} did not return a task id: {1}'.format(what, e), **extra)
    task, last_error = poll(proxmox_module, _now() + timeout, probe)
    if task is None:
        module.fail_json(
            msg='Timed out after {0}s waiting for the {1} task {2}{3}'.format(
                timeout, what, upid, ': {0}'.format(last_error) if last_error else '.'),
            log=task_log_tail(proxmox_module, upid), **extra)
    if task.get('exitstatus') != 'OK':
        extra['task'] = task
        module.fail_json(
            msg='The {0} task {1} failed: {2}'.format(what, upid, task.get('exitstatus', 'unknown')),
            log=task_log_tail(proxmox_module, upid), **extra)
    return task


def split_list(value):
    """A PVE comma (or space/semicolon) separated list as a list of non-empty strings."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = re.split(r'[,;\s]+', str(value))
    return [str(item).strip() for item in items if str(item).strip()]


def pve_bool(value, default=False):
    """PVE boolean values (1, '1', 0, 'true', ...) as bool; None gives default."""
    if value is None or value == '':
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')
