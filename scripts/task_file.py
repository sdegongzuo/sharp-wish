"""Read a sharp-wish snapshot or publish it if the expected bytes still match."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile


class Conflict(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def target(slug):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("expected a kebab-case slug, without .md")
    if os.name == "nt" and re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[0-9]", slug):
        raise ValueError("reserved Windows device name")
    root = Path.cwd() / ".sharp-wish"
    path = root / (slug + ".md")
    if root.is_symlink() or root.resolve() != root or path.is_symlink():
        raise ValueError("refusing redirected task path")
    return path


def publish(path, expected, data):
    text = data.decode("utf-8-sig")
    if not re.match(r"<!-- sharp-wish: (draft|ready|working|verifying|blocked|done) -->(?:\r?\n|$)", text):
        raise ValueError("invalid task header")
    if not text.partition("\n")[2].strip():
        raise ValueError("empty task body")
    path.parent.mkdir(exist_ok=True)
    lock = path.with_suffix(".lock")
    try:
        stream = lock.open("x", encoding="ascii")
    except FileExistsError:
        raise Conflict("busy: inspect lock owner, then reread")
    try:
        with stream:
            stream.write(str(os.getpid()))
        current = digest(path.read_bytes()) if path.exists() else "new"
        if current != expected:
            raise Conflict("stale snapshot: reread and reconcile")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as out:
                tmp = Path(out.name)
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    finally:
        try:
            lock.unlink()
        except OSError as error:
            print(f"check snapshot and lock before retrying: {error}", file=sys.stderr)
            raise
    return digest(data)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("slug")
    cli.add_argument("--expect", help="write UTF-8 stdin, given the last SHA-256 or 'new'")
    args = cli.parse_args()
    path = target(args.slug)
    if args.expect is None:
        data = path.read_bytes()
        sys.stdout.buffer.write(digest(data).encode("ascii") + b"\n" + data)
    else:
        print(publish(path, args.expect, sys.stdin.buffer.read()))


if __name__ == "__main__":
    try:
        main()
    except Conflict as error:
        print(error, file=sys.stderr)
        sys.exit(3)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
