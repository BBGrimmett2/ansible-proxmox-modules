# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r"""
---
module_utils: _zfs
short_description: Helpers for the Proxmox VE ZFS pool modules
description:
  - Reads ZFS pools through C(/nodes/{node}/disks/zfs), flattens the vdev tree of
    C(/nodes/{node}/disks/zfs/{name}) and derives a pool's RAID level and devices.
author:
  - Steve Fulmer (@stevefulme1)
"""

import os
import re

# zpool status sections that are not data vdevs.
AUX_SECTIONS = ('logs', 'cache', 'spares', 'special', 'dedup')
COUNTERS = ('read', 'write', 'cksum')


def list_pools(api, node):
    """GET /nodes/{node}/disks/zfs; raises on API errors."""
    pools = api.nodes(node).disks.zfs.get()
    if pools is None:
        return []
    if not isinstance(pools, list):
        raise ValueError('unexpected /nodes/{0}/disks/zfs response: {1!r}'.format(node, pools))
    return pools


def pool_detail(api, node, name):
    return api.nodes(node).disks.zfs(name).get() or {}


def _top_vdevs(detail):
    """The pool's top-level vdevs (the pool's own entry in the tree is skipped)."""
    children = detail.get('children') or []
    if len(children) == 1 and children[0].get('name') == detail.get('name') and children[0].get('children'):
        children = children[0]['children']
    return children


def flatten_vdevs(detail):
    """Every vdev of the tree as a flat list with its parent path and error counters."""
    flat = []

    def walk(entries, parents):
        for entry in entries or []:
            item = dict(name=entry.get('name'), parent='/'.join(parents) or None, state=entry.get('state'),
                        leaf=not entry.get('children'))
            for counter in COUNTERS:
                item[counter] = _count(entry.get(counter))
            if entry.get('msg'):
                item['msg'] = entry['msg']
            flat.append(item)
            walk(entry.get('children'), parents + [entry.get('name') or ''])
    walk(detail.get('children'), [])
    return flat


def _count(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def error_totals(flat):
    totals = dict((c, 0) for c in COUNTERS)
    for item in flat:
        if item['leaf']:
            for counter in COUNTERS:
                if isinstance(item[counter], int):
                    totals[counter] += item[counter]
    return totals


def layout(detail):
    """(raidlevel, leaf device names) of the pool's data vdevs; raidlevel None if unknown."""
    kinds = []
    leaves = []
    for vdev in _top_vdevs(detail):
        name = vdev.get('name') or ''
        if name in AUX_SECTIONS:
            continue
        if vdev.get('children'):
            match = re.match(r'^(mirror|raidz[123]?|draid[123]?)', name)
            kinds.append(match.group(1) if match else name)
            leaves.extend(c.get('name') for c in vdev['children'] if c.get('name'))
        else:
            kinds.append('single')
            leaves.append(name)
    kinds = sorted(set(kinds))
    if not kinds:
        return None, leaves
    if len(kinds) > 1:
        return '+'.join(kinds), leaves
    kind = kinds[0]
    if kind == 'raidz1':
        kind = 'raidz'
    if kind == 'draid1':
        kind = 'draid'
    if kind == 'mirror' and sum(1 for v in _top_vdevs(detail) if (v.get('name') or '').startswith('mirror')) > 1:
        kind = 'raid10'
    return kind, leaves


def device_names(device, disks):
    """Names a requested device may appear under in zpool status: its basename and its by-id basename."""
    names = set([os.path.basename(device)])
    for disk in disks or []:
        if device in (disk.get('devpath'), disk.get('by_id_link')):
            for path in (disk.get('devpath'), disk.get('by_id_link')):
                if path:
                    names.add(os.path.basename(path))
    return names


def leaf_matches(leaf, name):
    """True if the zpool leaf is the device 'name' or a partition of it."""
    leaf = os.path.basename(leaf or '')
    if not leaf.startswith(name):
        return False
    rest = leaf[len(name):]
    if not rest:
        return True
    if name[-1].isdigit():
        return re.match(r'^(-part\d+|p\d+)$', rest) is not None
    return re.match(r'^(-part\d+|\d+)$', rest) is not None


def match_devices(devices, leaves, disks):
    """(unmatched requested devices, unmatched leaves)."""
    remaining = list(leaves)
    missing = []
    for device in devices:
        names = device_names(device, disks)
        hit = next((leaf for leaf in remaining if any(leaf_matches(leaf, n) for n in names)), None)
        if hit is None:
            missing.append(device)
        else:
            remaining.remove(hit)
    return missing, remaining
