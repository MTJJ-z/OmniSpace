"""Loopback guard for Python processes in the disposable HA lab.

It covers Python socket operations. It does not confine native code.
"""

import ipaddress
import socket
import sys


def _local(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _local_only(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.bind"):
        sock, address = args
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            if event == "socket.bind" and address == ("", 0):  # Paho client source port
                return
            if not _local(address[0]):
                raise PermissionError("The OmniSpace simulation only uses loopback sockets")
    if event == "socket.getaddrinfo" and args[0] is not None and not _local(args[0]):
        raise PermissionError("Name resolution disabled in this disposable lab")


sys.addaudithook(_local_only)
OMNI_LOOPBACK = True
