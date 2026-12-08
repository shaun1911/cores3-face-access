"""CLI for the face-access server: bulk import, device provisioning, device simulator.

    python cli.py import samples\\obama.jpg --code P001 --name "Obama"
    python cli.py import samples\\biden.jpg --code P002 --name "Biden" --unauthorized
    python cli.py import-dir export\\faces --map export\\map.csv
    python cli.py register --serial CORE3-0001 --name "前台"
    python cli.py simulate samples\\obama2.jpg --uid <uid> --token <token>
    python cli.py persons | devices | events
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests  # noqa: E402

from app.face import FaceEngine, decode_image  # noqa: E402
from app.store import DEFAULT_DB, Store  # noqa: E402

IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def _open(db: str | None) -> Store:
    return Store(db or DEFAULT_DB)


def cmd_import(args) -> int:
    store = _open(args.db)
    engine = FaceEngine()
    paths = [Path(p) for p in args.paths]
    mapping: dict[str, str] = {}
    if args.map:
        with open(args.map, newline="", encoding="utf-8-sig") as fh:
            for row in csv.reader(fh):
                if len(row) >= 2:
                    mapping[Path(row[0]).stem] = row[1]
    rc = 0
    for p in paths:
        if not p.exists():
            print(f"[skip] {p} not found")
            rc = 1
            continue
        code = args.code or mapping.get(p.stem) or p.stem
        img = decode_image(p.read_bytes())
        if img is None:
            print(f"[skip] {p.name}: decode failed")
            rc = 1
            continue
        face = engine.largest_face(img)
        if face is None:
            print(f"[skip] {p.name}: no face detected")
            rc = 1
            continue
        pid = store.upsert_person(code, args.name, not args.unauthorized, args.note)
        store.add_embedding(pid, face.embedding, source=str(p))
        print(f"[ok] {p.name} -> code={code} person_id={pid} authorized={not args.unauthorized} "
              f"bbox={face.bbox} det={face.score:.3f}")
    print(f"total persons={store.person_count()} embeddings={store.embedding_count()}")
    return rc


def cmd_import_dir(args) -> int:
    root = Path(args.dir)
    if not root.exists():
        print(f"no such directory: {root}")
        return 1
    files = [p for p in sorted(root.rglob("*")) if p.suffix.lower() in IMG_EXT]
    if not files:
        print(f"no images under {root}")
        return 1
    args.paths = [str(p) for p in files]
    return cmd_import(args)


def cmd_register(args) -> int:
    url = args.url.rstrip("/") + "/v1/devices/register"
    body = {"serial": args.serial, "name": args.name, "rotate_token": True}
    r = requests.post(url, json=body, timeout=10)
    print(r.status_code, r.text)
    return 0 if r.ok else 1


def cmd_simulate(args) -> int:
    url = args.url.rstrip("/") + "/v1/recognize"
    data = Path(args.image).read_bytes()
    r = requests.post(
        url,
        headers={"X-Device-Uid": args.uid, "X-Device-Token": args.token},
        files={"image": (Path(args.image).name, data, "image/jpeg")},
        timeout=30,
    )
    print(r.status_code)
    try:
        print(json.dumps(r.json(), ensure_ascii=False, indent=2))
    except Exception:
        print(r.text)
    return 0 if r.ok else 1


def cmd_who(args) -> int:
    """Answer exactly one question: this face -> which StaffID?"""
    store = _open(args.db)
    engine = FaceEngine()
    data = Path(args.image).read_bytes()
    img = decode_image(data)
    if img is None:
        print("[err] cannot decode image")
        return 2
    face = engine.largest_face(img)
    if face is None:
        print("[err] no face in image")
        return 2
    match, best_sim = store.identify(face.embedding)
    threshold = store.threshold
    if match is None:
        print(f"UNKNOWN  best_similarity={best_sim:.4f}  (threshold {threshold:.2f})")
        return 3
    print(f"staff_id={match.code}  name={match.name or '-'}  "
          f"similarity={match.similarity:.4f}  authorized={'yes' if match.authorized else 'no'}")
    return 0


def cmd_persons(args) -> int:
    for p in _open(args.db).list_persons():
        print(f"{p['code']:10s} authorized={p['authorized']!s:5s} photos={p['photos']:2d} name={p['name']}")
    return 0


def cmd_devices(args) -> int:
    for d in _open(args.db).list_devices():
        print(f"{d.uid:18s} serial={d.serial} name={d.name} seen={d.seen_count} last={d.last_seen_at}")
    return 0


def cmd_events(args) -> int:
    for e in _open(args.db).list_events(args.limit):
        print(f"{e['created_at']} {e['decision']:10s} person={e['person_code'] or '-':8s} "
              f"sim={e['similarity'] if e['similarity'] is None else round(e['similarity'], 3)} "
              f"device={e['device_uid']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="face-access server CLI")
    ap.add_argument("--db", default=None, help="sqlite path (default: data/face_access.db)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("import", help="enroll one or more image files")
    p.add_argument("paths", nargs="+")
    p.add_argument("--code")
    p.add_argument("--name")
    p.add_argument("--note")
    p.add_argument("--unauthorized", action="store_true")
    p.add_argument("--map", help="csv: <image path>,<person code>")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("import-dir", help="enroll every image under a directory")
    p.add_argument("dir")
    p.add_argument("--code")
    p.add_argument("--name")
    p.add_argument("--note")
    p.add_argument("--unauthorized", action="store_true")
    p.add_argument("--map", help="csv: <image path>,<person code>")
    p.set_defaults(func=cmd_import_dir)

    p = sub.add_parser("register", help="register a device and print uid+token")
    p.add_argument("--serial", required=True)
    p.add_argument("--name")
    p.add_argument("--url", default="http://127.0.0.1:8765")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("simulate", help="post an image as if it came from a device")
    p.add_argument("image")
    p.add_argument("--uid", required=True)
    p.add_argument("--token", required=True)
    p.add_argument("--url", default="http://127.0.0.1:8765")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("persons")
    p.set_defaults(func=cmd_persons)
    p = sub.add_parser("who", help="image -> StaffID (the one question that matters)")
    p.add_argument("image")
    p.set_defaults(func=cmd_who)
    p = sub.add_parser("devices")
    p.set_defaults(func=cmd_devices)
    p = sub.add_parser("events")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_events)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
