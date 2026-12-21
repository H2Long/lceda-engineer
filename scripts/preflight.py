"""Read-only CLI handshake. Never open, close, select, edit or switch a session."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys


def probe(cli, run=subprocess.run):
    def query(*cmd):
        proc = run([cli,*cmd],capture_output=True,timeout=25,encoding="utf-8")
        if proc.returncode:
            raise ValueError(f"{cmd} exited {proc.returncode}")
        data = json.loads(proc.stdout)
        if data.get("ok") is not True or "value" not in data:
            raise ValueError(f"{cmd} failed: {data.get('error',{}).get('code','invalid envelope')}")
        value = data["value"]
        if isinstance(value,dict) and value.get("ok",True) is not True:
            raise ValueError(f"{cmd} inner failure")
        return value

    status = query("doctor")
    if (status.get("connected") is not True or status.get("versionMatch") is not True
            or not status.get("endpoint") or not status.get("bridgeVersion")):
        raise ValueError("doctor connection/version not confirmed")
    mode = query("mode","query")["mode"]
    if not isinstance(mode,str) or mode.lower() not in {"online","offline","half_offline"}:
        raise ValueError("unknown mode")
    rows = query("session","list")
    if isinstance(rows,dict):
        rows = rows["sessions"]
    if not isinstance(rows,list) or any(row.get("origin") not in ("user","cli") for row in rows):
        raise ValueError("unknown session schema")
    return dict(ok=True, endpoint=status["endpoint"], version=status["bridgeVersion"],
                mode=mode, sessions=Counter(row["origin"] for row in rows),
                coverage="Connection only. No active document or target identity asserted.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", default="lceda-pro")
    args = parser.parse_args()
    try:
        if Path(args.cli).stem not in {"lceda-pro","easyeda-pro"}:
            raise ValueError("specify the detected EasyEDA/JLCEDA Pro executable")
        print(json.dumps(probe(args.cli),ensure_ascii=False))
    except Exception as exc:
        print(json.dumps(dict(ok=False,error=str(exc)),ensure_ascii=False))
        sys.exit(2)
