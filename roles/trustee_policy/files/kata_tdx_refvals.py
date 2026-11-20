#!/usr/bin/env python3
# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Compute the TDX reference values of a running Kata TD from its QEMU process (run on the node, as root).

usage: kata_tdx_refvals.py <sandbox id>
Prints JSON: mr_td, rtmr_1, rtmr_2, tdvfkernel, tdvfkernelparams (hex), and the inputs used.

Kata's TDX TDs boot directly: TDVF firmware (-bios), kernel (-kernel), command line (-append), no initrd.
  mr_td            the TDVF pages the TDX module adds and measures (TDH.MEM.PAGE.ADD / TDH.MR.EXTEND)
  rtmr_1           the kernel's Authenticode digest, then the four fixed boot events
  rtmr_2           the command line (UTF-16LE + NUL), the only RTMR2 event without an initrd
  tdvfkernel       the kernel's Authenticode digest (the event log's File(kernel) event)
  tdvfkernelparams the command line's digest (the event log's LOADED_IMAGE::LoadOptions event)
QEMU >= 10.2 leaves the kernel's setup header unpatched for confidential guests (hw/i386/x86-common.c), so
the digest is the kernel file's own (Kata 4.2.0 ships QEMU 11.0.1). The Authenticode and TDVF code follows virtee/tdx-measure (Apache-2.0).
"""
import glob
import hashlib
import json
import struct
import sys


def authenticode_sha384(d):
    le = lambda fmt, off: struct.unpack_from("<" + fmt, d, off)[0]
    pe = le("I", 0x3C)
    if le("I", pe) != 0x00004550:
        sys.exit("the kernel is not a PE/COFF image")
    coff = pe + 4
    opt_size = le("H", coff + 16)
    opt = coff + 20
    cks = opt + 64
    cert = opt + (112 if le("H", opt) == 0x20B else 96) + 4 * 8
    soh = le("I", opt + 60)
    h = hashlib.sha384()
    h.update(d[0:cks])
    h.update(d[cks + 4:cert])
    h.update(d[cert + 8:soh])
    summed = soh
    secs = []
    for i in range(le("H", coff + 2)):
        s = opt + opt_size + i * 40
        if le("I", s + 16) > 0:
            secs.append((le("I", s + 20), le("I", s + 16)))
    for off, size in sorted(secs):
        h.update(d[off:min(off + size, len(d))])
        summed += size
    # as EDK2's MeasureBootPeCoff.c (what OVMF measures): bytes after the last section are hashed whenever the
    # file is longer, minus a certificate table if there is one; no padding (tdx-measure differs on both)
    ct_size = le("I", cert + 4) if le("I", cert) > 0 else 0
    if len(d) > summed + ct_size:
        h.update(d[summed:len(d) - ct_size])
    return h.digest()


def guid(g):
    return b"".join(bytes.fromhex(x)[::-1] if i <= 2 else bytes.fromhex(x) for i, x in enumerate(g.split("-")))


def mrtd(fw):
    off = len(fw) - 32
    if fw[off - 16:off] != guid("96b582de-1fb2-45f7-baea-a366c55a082d"):
        sys.exit("the firmware has no TDVF table footer")
    tlen = struct.unpack_from("<H", fw, off - 18)[0]
    tables = fw[off - 18 - tlen:off - 18]
    o, data = len(tables), None
    while o >= 18:
        elen = struct.unpack_from("<H", tables, o - 18)[0]
        if tables[o - 16:o] == guid("e47a6535-984a-4798-865e-4685a7bf8ec2"):
            data = tables[o - 18 - elen:o - 18]
            break
        o -= elen
    if data is None:
        sys.exit("the firmware has no TDX metadata")
    m = len(fw) - struct.unpack_from("<I", data, len(data) - 4)[0]
    if fw[m:m + 4] != b"TDVF" or struct.unpack_from("<I", fw, m + 8)[0] != 1:
        sys.exit("unsupported TDVF metadata")
    h = hashlib.sha384()
    for i in range(struct.unpack_from("<I", fw, m + 12)[0]):
        d_off, _raw, addr, msize, _typ, attr = struct.unpack_from("<IIQQII", fw, m + 16 + 32 * i)
        for page in range(msize // 0x1000):
            if not attr & 2:
                h.update(b"MEM.PAGE.ADD".ljust(16, b"\0") + struct.pack("<Q", addr + page * 0x1000) + b"\0" * 104)
            if attr & 1:
                for c in range(16):
                    gpa = addr + page * 0x1000 + c * 0x100
                    h.update(b"MR.EXTEND".ljust(16, b"\0") + struct.pack("<Q", gpa) + b"\0" * 104)
                    s = d_off + page * 0x1000 + c * 0x100
                    h.update(fw[s:s + 0x100])
    return h.digest()


def extend(events):
    r = b"\0" * 48
    for e in events:
        r = hashlib.sha384(r + e).digest()
    return r


def qemu_args(sandbox):
    for p in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            a = open(p, "rb").read().split(b"\0")
        except OSError:
            continue
        a = [x.decode("utf-8", "replace") for x in a if x]
        if a and "qemu-system" in a[0] and f"sandbox-{sandbox}" in a:
            return a
    sys.exit(f"no QEMU process for sandbox {sandbox}")


def arg(a, name):
    return a[a.index(name) + 1] if name in a else None


sha = lambda b: hashlib.sha384(b).digest()
a = qemu_args(sys.argv[1])
if "confidential-guest-support=tdx" not in (arg(a, "-machine") or ""):
    sys.exit("this QEMU is not a TDX guest")
if arg(a, "-initrd") or arg(a, "-shim"):
    sys.exit("the TD boots with an initrd or a shim: not supported by this computation")
bios, kernel, cmdline = arg(a, "-bios"), arg(a, "-kernel"), arg(a, "-append")
if not (bios and kernel and cmdline):
    sys.exit("the TD's QEMU has no -bios, -kernel or -append: not a Kata direct boot")
kd = authenticode_sha384(open(kernel, "rb").read())
cd = sha(cmdline.encode("utf-16-le") + b"\0\0")
actions = [sha(b"Calling EFI Application from Boot Option"), sha(b"\0\0\0\0"),
           sha(b"Exit Boot Services Invocation"), sha(b"Exit Boot Services Returned with Success")]
print(json.dumps({
    "mr_td": mrtd(open(bios, "rb").read()).hex(),
    "rtmr_1": extend([kd] + actions).hex(),
    "rtmr_2": extend([cd]).hex(),
    "tdvfkernel": kd.hex(),
    "tdvfkernelparams": cd.hex(),
    "bios": bios, "kernel": kernel, "cmdline_sha256": hashlib.sha256(cmdline.encode()).hexdigest(),
}))
