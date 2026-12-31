"""Run a program that can open Unix sockets but no IP socket. Linux only.

usage: linked_sandbox.py PROGRAM [ARG...]

The kernel kills the whole process with SIGSYS on any other socket family, and child processes
inherit the filter. If the filter cannot be installed, PROGRAM never starts.
"""
import ctypes
import os
import platform
import resource
import socket
import struct
import sys

SECCOMP_SET_MODE_FILTER = 1
PR_SET_NO_NEW_PRIVS = 38
KILL, DENY, ALLOW = 0x80000000, 0x00050000 | 38, 0x7FFF0000  # DENY returns ENOSYS.
LOAD, JUMP_EQ, JUMP_GE, RETURN = 0x20, 0x15, 0x35, 0x06
IO_URING_SETUP = 425  # It can open sockets without the socket call.
# Machine: audit architecture, seccomp(2), socket(2)
MACHINES = {'x86_64': (0xC000003E, 317, 41), 'aarch64': (0xC00000B7, 277, 198)}


def install():
    arch, seccomp, socket_call = MACHINES[platform.machine()]
    program = [
        (LOAD, 0, 0, 4), (JUMP_EQ, 1, 0, arch), (RETURN, 0, 0, KILL),
        # Above this are x32 calls, which have their own socket number.
        (LOAD, 0, 0, 0), (JUMP_GE, 0, 1, 0x40000000), (RETURN, 0, 0, KILL),
        (JUMP_EQ, 0, 1, IO_URING_SETUP), (RETURN, 0, 0, DENY),
        (JUMP_EQ, 1, 0, socket_call), (RETURN, 0, 0, ALLOW),
        (LOAD, 0, 0, 16), (JUMP_EQ, 0, 1, socket.AF_UNIX), (RETURN, 0, 0, ALLOW),
        (RETURN, 0, 0, KILL),
    ]
    code = ctypes.create_string_buffer(b''.join(struct.pack('=HBBI', *step) for step in program))
    header = struct.pack('@HP', len(program), ctypes.addressof(code))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) or libc.syscall(seccomp, SECCOMP_SET_MODE_FILTER, 0, header):
        raise OSError(ctypes.get_errno(), 'the socket filter was refused')
    with open('/proc/self/status') as status:
        if 'Seccomp:\t2\n' not in status.read():
            raise OSError('the socket filter is not active')


if __name__ == '__main__':
    # A limit of 0 still feeds a core_pattern pipe. The kernel skips the dump at 1.
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    install()
    os.execv(sys.argv[1], sys.argv[1:])
