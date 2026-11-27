#| 50_seccomp: The system-call filter, as a classic BPF program handed to bubblewrap. Pure: bytes in, bytes out.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

BPF_LD_W_ABS, BPF_JEQ_K, BPF_JSET_K, BPF_RET_K = 0x20, 0x15, 0x45, 0x06
SECCOMP_ALLOW, SECCOMP_EPERM = 0x7FFF0000, 0x00050001
X32_BIT = 0x40000000                         # x32 numbers have this bit set; no Wine build uses that ABI
OFF_NR, OFF_ARCH, OFF_ARG0 = 0, 4, 16        # fields of struct seccomp_data


def blocked_numbers(column, allow=()):
    """System call numbers to refuse in one ABI (column of the tables in 10_tables); `allow` names EXTRA_SYSCALLS or groups to let through."""
    free = set()
    for n in allow: free.update(ALLOW_GROUPS.get(n, (n,)))
    nrs = [t[column] for t in BASE_SYSCALLS.values()] + [t[column] for n, t in EXTRA_SYSCALLS.items() if n not in free]
    return sorted({n for n in nrs if n is not None})


def assemble(items):
    """items: ("label", name) or (code, jt, jf, k) where jt/jf are skip counts or the names of labels further down. Returns the program's bytes."""
    pos, ins = {}, []
    for it in items:
        if it[0] == "label": pos[it[1]] = len(ins)
        else: ins.append(it)
    out = []
    for i, (code, jt, jf, k) in enumerate(ins):
        def skip(t):
            d = t if isinstance(t, int) else pos[t] - i - 1
            if not 0 <= d <= 255: raise ValueError("seccomp program: jump too far")
            return d
        out.append(struct.pack("=HBBI", code, skip(jt), skip(jf), k))
    return b"".join(out)


def seccomp_program(machine, allow=(), compat32=True):
    """The filter for this machine, or None if it has no table here. Unknown architectures are refused; x86_64 also takes i386 code (compat32)."""
    if machine not in ARCHES: return None
    audit, col, sock = ARCHES[machine]
    abis = [(audit, "abi0", blocked_numbers(col, allow), sock, machine == "x86_64")]
    if compat32 and machine in COMPAT32:
        a32, col32, sock32 = COMPAT32[machine]
        abis.append((a32, "abi1", blocked_numbers(col32, allow), sock32, False))
    it = [(BPF_LD_W_ABS, 0, 0, OFF_ARCH)]
    it += [(BPF_JEQ_K, lab, 0, a) for a, lab, *_ in abis]
    it.append((BPF_RET_K, 0, 0, SECCOMP_EPERM))
    for a, lab, nrs, sock, x32 in abis:
        it += [("label", lab), (BPF_LD_W_ABS, 0, 0, OFF_NR)]
        if x32: it.append((BPF_JSET_K, "deny", 0, X32_BIT))
        it.append((BPF_JEQ_K, lab + "s", 0, sock))
        it += [(BPF_JEQ_K, "deny", 0, n) for n in nrs]
        it.append((BPF_RET_K, 0, 0, SECCOMP_ALLOW))
        it += [("label", lab + "s"), (BPF_LD_W_ABS, 0, 0, OFF_ARG0)]
        it += [(BPF_JEQ_K, "ok", 0, f) for f in SOCKET_FAMILIES]
        it.append((BPF_RET_K, 0, 0, SECCOMP_EPERM))
    it += [("label", "ok"), (BPF_RET_K, 0, 0, SECCOMP_ALLOW), ("label", "deny"), (BPF_RET_K, 0, 0, SECCOMP_EPERM)]
    return assemble(it)


def seccomp_file(prog):
    """An open, rewound file holding the program, to pass to bubblewrap as --seccomp FD."""
    f = tempfile.TemporaryFile()
    f.write(prog); f.flush(); f.seek(0)
    return f
