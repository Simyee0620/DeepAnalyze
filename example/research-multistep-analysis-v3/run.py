#!/usr/bin/env python3
"""One-shot wrapper: deterministic pipeline + finalize + manifest.

The upstream public 6a package (8731030lu/multistep-data-analysis-skill v2.1.1)
provides pipeline.py and finalize.py. This wrapper keeps that engine unchanged,
adds a single command for the 64-request/900s budget, and records an input/output
SHA-256 manifest after finalization.
"""
from __future__ import annotations
import argparse, hashlib, json, os, platform, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent

def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def hashes(root: Path, exclude: set[str]) -> dict:
    out = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(root)).replace("\\", "/")
            if rel in exclude or rel.endswith(".log"):
                continue
            try:
                out[rel] = {"bytes": p.stat().st_size, "sha256": sha_file(p)}
            except OSError:
                pass
    return out

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--rules", default=None)
    ap.add_argument("--deadline-seconds", type=int, default=None,
                    help="recorded budget; the upstream engine is not interrupted")
    args = ap.parse_args(argv)
    case = Path(args.case); work = Path(args.work); out = Path(args.out)
    work.mkdir(parents=True, exist_ok=True); out.mkdir(parents=True, exist_ok=True)
    started = time.time(); commands = []
    cmd = [sys.executable, "-B", str(HERE / "pipeline.py"), "--case", str(case), "--work", str(work), "--out", str(out)]
    if args.rules:
        cmd += ["--rules", str(args.rules)]
    commands.append(cmd); rc1 = subprocess.call(cmd)
    cmd2 = [sys.executable, "-B", str(HERE / "finalize.py"), "--case", str(case), "--out", str(out)]
    commands.append(cmd2); rc2 = subprocess.call(cmd2)
    out_hashes = hashes(out, {"run_manifest.json"})
    in_hashes = hashes(case, set())
    result = {}
    try:
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    try:
        import importlib.metadata as md
        versions = {k: md.version(k) for k in ("numpy", "pandas", "scipy", "matplotlib", "openpyxl") if _has(k, md)}
    except Exception:
        versions = {}
    manifest = {
        "schema_version": "multistep-run-manifest/v1",
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.time() - started, 3),
        "deadline_seconds": args.deadline_seconds,
        "commands": commands,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": versions,
        "input_hashes": in_hashes,
        "output_hashes": out_hashes,
        "upstream_engine": "8731030lu/multistep-data-analysis-skill v2.1.1",
        "note": "Manifest computed after finalization; it excludes itself and log files.",
    }
    (out / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result.get("status"), "pipeline_rc": rc1, "finalize_rc": rc2,
                      "case_id": result.get("case_id"), "elapsed_seconds": manifest["elapsed_seconds"]}, ensure_ascii=False))
    return 0 if rc1 == 0 and rc2 == 0 else 1

def _has(name: str, md) -> bool:
    try:
        md.version(name); return True
    except Exception:
        return False

if __name__ == "__main__":
    raise SystemExit(main())
