"""
Network interface information: which IPv4 addresses this PC has, which one
is the Ethernet cable, and whether it is a link-local (169.254.x.x) address.

When two Windows PCs are joined by a cable and nobody sets an IP, Windows
gives each side an automatic 169.254.x.x/16 address (APIPA) after a short
wait. Both ends are then on the same subnet, so LANShare can find and reach
the other PC without any manual IP configuration.
"""

import ipaddress
import socket

try:
    import psutil
except ImportError:        # interface names and link speed are skipped
    psutil = None


def _kind(ip):
    a = ipaddress.ip_address(ip)
    if a.is_loopback:
        return "loopback"
    if a.is_link_local:
        return "link-local"
    if a.is_private:
        return "private"
    return "public"


def _broadcast(ip, netmask):
    try:
        net = ipaddress.ip_network("%s/%s" % (ip, netmask), strict=False)
        return str(net.broadcast_address)
    except ValueError:
        return None


def _guess_wired(name):
    low = (name or "").lower()
    if any(w in low for w in ("wi-fi", "wifi", "wlan", "wireless", "bluetooth", "vethernet", "virtual",
                              "vmware", "vbox", "docker", "veth", "hyper-v", "tailscale", "vpn")):
        return False
    if low.startswith(("wl", "br-", "virbr", "lo")):
        return False
    return "ethernet" in low or "local area connection" in low or low.startswith(("eth", "en"))


def interfaces(include_loopback=False):
    """
    List of dicts: iface, ip, netmask, broadcast, kind, wired, up, speed_mbps.
    """
    result = []
    if psutil:
        stats = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            st = stats.get(name)
            for a in addrs:
                if a.family != socket.AF_INET:
                    continue
                kind = _kind(a.address)
                if kind == "loopback" and not include_loopback:
                    continue
                mask = a.netmask or ("255.255.0.0" if kind == "link-local" else "255.255.255.0")
                result.append({
                    "iface": name,
                    "ip": a.address,
                    "netmask": mask,
                    "broadcast": a.broadcast or _broadcast(a.address, mask),
                    "kind": kind,
                    "wired": _guess_wired(name),
                    "up": bool(st.isup) if st else True,
                    "speed_mbps": (st.speed if st and st.speed else None),
                })
    if not result:
        for ip in _fallback_ips():
            kind = _kind(ip)
            if kind == "loopback" and not include_loopback:
                continue
            mask = "255.255.0.0" if kind == "link-local" else "255.255.255.0"
            result.append({"iface": "?", "ip": ip, "netmask": mask, "broadcast": _broadcast(ip, mask),
                           "kind": kind, "wired": None, "up": True, "speed_mbps": None})
    # Wired and link-local first: that is almost always the cable.
    result.sort(key=lambda d: (d["kind"] == "loopback", not d["wired"], d["kind"] != "link-local"))
    return result


def _fallback_ips():
    ips = set()
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    try:   # the address the OS would use for outside traffic (no packet is sent)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ips)


def local_ips(include_loopback=False):
    return [d["ip"] for d in interfaces(include_loopback)]


def describe(d):
    tag = {"link-local": "auto IP (no config)", "private": "LAN", "public": "public",
           "loopback": "loopback"}[d["kind"]]
    speed = (" %d Mbit/s" % d["speed_mbps"]) if d.get("speed_mbps") else ""
    return "%s  %s  [%s%s]" % (d["ip"], d["iface"], tag, speed)
