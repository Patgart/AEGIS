# SPDX-License-Identifier: AGPL-3.0-only
"""Run inside a container (python3 - <label> < route-check.py): fail if it has a usable default route.

Prints the container's IPv4 and IPv6 routing tables as evidence. The kernel's IPv6 table always
contains an unreachable ::/0 entry on the loopback device (RTF_REJECT); that is not a route off
the container and is reported, not counted.
"""

import os
import sys

RTF_REJECT = 0x0200
label = sys.argv[1] if len(sys.argv) > 1 else "container"
usable = []
with open("/proc/net/route") as f:
    for line in f.read().splitlines()[1:]:
        fields = line.split()
        iface, dest, flags, mask = fields[0], fields[1], fields[3], fields[7]
        print("v4", iface, dest, "mask", mask, "flags", flags)
        if dest == "00000000" and mask == "00000000" and iface != "lo" and not int(flags, 16) & RTF_REJECT:
            usable.append(("v4", iface))
if os.path.exists("/proc/net/ipv6_route"):
    with open("/proc/net/ipv6_route") as f:
        for line in f.read().splitlines():
            dest, plen, _src, _splen, _nh, _metric, _ref, _use, flags, iface = line.split()
            print("v6", dest, plen, "flags", flags, iface)
            if dest == "0" * 32 and plen == "00" and iface != "lo" and not int(flags, 16) & RTF_REJECT:
                usable.append(("v6", iface))
else:
    print("v6 not available in this kernel")
print(label, "usable default routes:", usable or "none")
sys.exit(1 if usable else 0)
