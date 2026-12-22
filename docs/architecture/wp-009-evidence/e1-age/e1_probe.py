# SPDX-License-Identifier: AGPL-3.0-only
"""WP-009 D3 / E1 dependency decision evidence (COORD-20261222-PO-022). Not product code, no
dependency adoption: exercises the age v1.4.0 release binaries (verified separately, see
README.md) as an *external* tool on synthetic data in a disposable container.

Run inside a container with no network, read-only root, as an unprivileged user:
    docker run --rm --network none --read-only --tmpfs /tmp --user 10001:10001 \
      --cap-drop ALL --security-opt no-new-privileges:true \
      -v <dir with age, age-keygen, age-inspect>:/age:ro -v <this dir>:/p:ro \
      python:3.14-slim-trixie@sha256:... python3 -I -B /p/e1_probe.py /age

Cases (PASS/FAIL each):
  A1 round trip with two recipients (operator identity, off-host recovery identity); each
     identity decrypts alone; a third identity cannot.
  A2 bounded processing: peak RSS of encrypt and decrypt for 8 MiB and 256 MiB inputs stays
     within a fixed bound and does not grow with the input (streaming).
  A3 integrity: one flipped ciphertext byte, a truncated file, an appended byte, a swapped
     chunk and a modified header are refused with a non-zero exit. Recorded, not asserted:
     whether the output written before the refusal is complete plaintext (it is for trailing
     data), so the caller must decrypt into a temporary file and use it only on exit 0.
  A4 recipient trust: anyone holding the PUBLIC recipient can create an archive the operator's
     identity decrypts without error, so successful decryption proves no origin (D11: origin
     and expected set identity must come from a protected operator record, here the SHA-256 of
     the archive recorded at backup time).
  A5 header inspection without decryption (age-inspect --json): recipient stanza types and
     sizes only; no plaintext.
  A6 independence: decryption needs only the identity file and the binary (no AEGIS code,
     image, database or network).
Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

RSS_BOUND_KIB = 64 * 1024  # 64 MiB for any single age process
results: list[tuple[str, bool, str]] = []


def case(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}", flush=True)


def run(argv: list[str], stdin: bytes | None = None) -> tuple[int, bytes, bytes, int]:
    """(exit, stdout, stderr, peak RSS KiB of this child)."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    done = subprocess.run(argv, input=stdin, capture_output=True, check=False)  # noqa: S603
    after = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    # ru_maxrss of children is the maximum over all waited children: report it only when this
    # child raised it, otherwise "<= previous maximum".
    return done.returncode, done.stdout, done.stderr, max(after, 0) if after > before else -before


def write_pattern(path: Path, size: int) -> str:
    """Deterministic synthetic content; returns its SHA-256."""
    h = hashlib.sha256()
    block = hashlib.sha256(b"synthetic:wp-009-e1").digest() * 2048  # 64 KiB
    with path.open("wb") as f:
        left = size
        while left:
            part = block[: min(left, len(block))]
            f.write(part)
            h.update(part)
            left -= len(part)
    return h.hexdigest()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    age_dir = Path(sys.argv[1])
    age, keygen, inspect = (str(age_dir / n) for n in ("age", "age-keygen", "age-inspect"))
    work = Path(tempfile.mkdtemp(prefix="e1-"))
    version = run([age, "--version"])[1].decode().strip()
    print(f"age {version}; uid {os.getuid()}; network namespace without interfaces expected")

    ids = {}
    for name in ("operator", "recovery", "stranger"):
        key = work / f"{name}.key"
        code, _, err, _ = run([keygen, "-o", str(key)])
        pub = run([keygen, "-y", str(key)])[1].decode().strip()
        ids[name] = (key, pub)
        if code != 0:
            case(f"keygen {name}", False, err.decode()[:200])
    recipients = ["-r", ids["operator"][1], "-r", ids["recovery"][1]]

    # A1 round trip and recipient set
    plain = work / "set.tar"
    digest = write_pattern(plain, 8 << 20)
    enc = work / "set.tar.age"
    code, _, err, _ = run([age, "-e", *recipients, "-o", str(enc), str(plain)])
    outcomes = {}
    for name in ("operator", "recovery", "stranger"):
        out = work / f"out-{name}"
        c, _, e, _ = run([age, "-d", "-i", str(ids[name][0]), "-o", str(out), str(enc)])
        outcomes[name] = (c, sha(out) == digest if out.exists() else False)
    case(
        "A1 two recipients: each identity alone decrypts exactly; a third cannot",
        code == 0
        and outcomes["operator"] == (0, True)
        and outcomes["recovery"] == (0, True)
        and outcomes["stranger"][0] != 0,
        f"encrypt={code} operator={outcomes['operator']} recovery={outcomes['recovery']} "
        f"stranger exit={outcomes['stranger'][0]}",
    )

    # A2 bounded processing
    peaks = {}
    for size_mib in (8, 256):
        src = work / f"p{size_mib}"
        write_pattern(src, size_mib << 20)
        dst = work / f"p{size_mib}.age"
        back = work / f"p{size_mib}.out"
        # each measurement in a fresh helper process so ru_maxrss is per measurement
        probe = (
            "import resource,subprocess,sys;"
            "r=subprocess.run(sys.argv[1:],check=False).returncode;"
            "print(r, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)"
        )
        e_out = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-c", probe, age, "-e", *recipients, "-o", str(dst), str(src)],
            capture_output=True,
            check=False,
        ).stdout.split()
        d_out = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-I",
                "-c",
                probe,
                age,
                "-d",
                "-i",
                str(ids["operator"][0]),
                "-o",
                str(back),
                str(dst),
            ],
            capture_output=True,
            check=False,
        ).stdout.split()
        peaks[size_mib] = (int(e_out[0]), int(e_out[1]), int(d_out[0]), int(d_out[1]))
        same = sha(back) == sha(src)
        overhead = dst.stat().st_size - src.stat().st_size
        print(
            f"  {size_mib} MiB: encrypt exit/peak KiB {peaks[size_mib][:2]}, decrypt "
            f"{peaks[size_mib][2:]}, round trip {same}, ciphertext overhead {overhead} bytes"
        )
        for p in (src, dst, back):
            p.unlink()
    small, big = peaks[8], peaks[256]
    case(
        "A2 bounded memory: peak RSS below 64 MiB and not growing with a 32x larger input",
        all(x[0] == 0 and x[2] == 0 for x in (small, big))
        and max(big[1], big[3]) < RSS_BOUND_KIB
        and max(big[1], big[3]) < 2 * max(small[1], small[3]) + 8192,
        f"8 MiB peaks enc/dec {small[1]}/{small[3]} KiB; 256 MiB peaks {big[1]}/{big[3]} KiB",
    )

    # A3 integrity
    data = enc.read_bytes()
    header_end = data.index(b"\n---") + 1
    header_end = data.index(b"\n", header_end) + 1
    body = header_end + 16  # payload nonce
    chunk = 64 * 1024 + 16
    variants = {
        "flipped byte in the payload": data[: body + 100]
        + bytes([data[body + 100] ^ 1])
        + data[body + 101 :],
        "truncated by one chunk": data[: len(data) - chunk],
        "truncated by one byte": data[:-1],
        "appended byte": data + b"\0",
        "swapped first two chunks": data[:body]
        + data[body + chunk : body + 2 * chunk]
        + data[body : body + chunk]
        + data[body + 2 * chunk :],
        "modified header MAC": data[: header_end - 5]
        + (b"A" if data[header_end - 5 : header_end - 4] != b"A" else b"B")
        + data[header_end - 4 :],
    }
    refused = {}
    for label, blob in variants.items():
        bad = work / "bad.age"
        bad.write_bytes(blob)
        out = work / "bad.out"
        c, _, e, _ = run([age, "-d", "-i", str(ids["operator"][0]), "-o", str(out), str(bad)])
        complete = out.exists() and sha(out) == digest
        refused[label] = (c, complete, e.decode().strip().splitlines()[0][:90] if e else "")
        if out.exists():
            out.unlink()
    case(
        "A3 tampering refused with a non-zero exit",
        all(c != 0 for c, _, _ in refused.values()),
        "; ".join(
            f"{k}: exit {v[0]}, complete plaintext {v[1]} ({v[2]})" for k, v in refused.items()
        ),
    )

    leaked = [k for k, v in refused.items() if v[1]]
    print(
        "  OBSERVATION: output written before the refusal is complete plaintext for: "
        f"{leaked or 'none'}; partial plaintext may exist for the others. Integration rule: "
        "decrypt into a private temporary file and use it only after exit 0."
    )

    # A4 recipient trust: a forged archive made with the public recipient only
    forged_plain = work / "forged.tar"
    forged_plain.write_bytes(b"synthetic:forged set from someone holding only the public key")
    forged = work / "forged.age"
    c1, _, _, _ = run([age, "-e", "-r", ids["operator"][1], "-o", str(forged), str(forged_plain)])
    c2, _, _, _ = run(
        [age, "-d", "-i", str(ids["operator"][0]), "-o", str(work / "f.out"), str(forged)]
    )
    record = {"set_id": "00000000-0000-4000-9000-000000000001", "archive_sha256": sha(enc)}
    case(
        "A4 decryption proves no origin; the protected operator record's digest does",
        c1 == 0
        and c2 == 0
        and sha(forged) != record["archive_sha256"]
        and sha(enc) == record["archive_sha256"],
        f"forged archive encrypt={c1} decrypt={c2} (accepted by age); digest matches the "
        f"record: genuine={sha(enc) == record['archive_sha256']} "
        f"forged={sha(forged) == record['archive_sha256']}",
    )

    # A5 header inspection
    c, out, err, _ = run([inspect, "--json", str(enc)])
    try:
        info = json.loads(out)
        text = json.dumps(info)
    except ValueError:
        info, text = {}, out.decode()[:200]
    case(
        "A5 header inspection without an identity (no plaintext)",
        c == 0 and "synthetic" not in text and digest not in text,
        f"exit={c} keys={sorted(info) if isinstance(info, dict) else '-'} {text[:240]}",
    )

    # A6 independence: only the binary and the identity file
    env = {"PATH": "/nonexistent"}
    out = work / "indep.out"
    c = subprocess.run(  # noqa: S603
        [age, "-d", "-i", str(ids["recovery"][0]), "-o", str(out), str(enc)],
        env=env,
        cwd="/",
        capture_output=True,
        check=False,
    ).returncode
    case(
        "A6 recovery with the binary and the off-host identity only (empty environment)",
        c == 0 and sha(out) == digest,
        f"exit={c} plaintext digest matches={out.exists() and sha(out) == digest}",
    )

    failed = [n for n, ok, _ in results if not ok]
    print(
        f"E1 age probe: {'PASS' if not failed else 'FAIL'} "
        f"({len(results) - len(failed)}/{len(results)})"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
