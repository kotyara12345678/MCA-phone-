#!/usr/bin/env python3
"""Make the Agent row in agents.db follow the MCA_VOICE_* env.

Since v7.4 the engine routes every call through agents.db, so the YAML
context (and its `pipeline`/`provider` keys) has no runtime effect. A legacy
row carrying `extra_json.pipeline` therefore keeps forcing the cascaded
pipeline even when the environment selects Gemini Live — the call comes up on
the old voice. The deploy runs this after the containers are up so the Agent
row matches the route the deploy just chose.

Idempotent: only rewrites rows whose extra_json actually changes.
"""
import json
import os
import sqlite3
import sys

DB_DEFAULT = "prod/data/operator/agents.db"
ENV_DEFAULT = "prod/.env"


def read_env_file(path: str) -> dict:
    """Minimal KEY=VALUE reader (quotes stripped, no interpolation)."""
    values = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip().strip("'\"")
    except OSError:
        pass
    return values


def main() -> int:
    db_path = os.getenv("AGENTS_DB_PATH") or DB_DEFAULT
    # The deploy writes the voice route into prod/.env, not into its own shell
    # environment, so read that file and let an explicit env var win.
    file_env = read_env_file(os.getenv("MCA_VOICE_ENV_FILE") or ENV_DEFAULT)
    provider = (os.getenv("MCA_VOICE_PROVIDER") or file_env.get("MCA_VOICE_PROVIDER", "")).strip()
    pipeline = (os.getenv("MCA_VOICE_PIPELINE") or file_env.get("MCA_VOICE_PIPELINE", "")).strip()

    if not os.path.exists(db_path):
        print(f"agents.db absent ({db_path}) -> YAML routing stays in effect")
        return 0

    con = sqlite3.connect(db_path, timeout=10.0)
    try:
        rows = con.execute("select slug, extra_json, provider from agents").fetchall()
        changed = 0
        for slug, raw, current_provider in rows:
            extra = json.loads(raw) if raw else {}
            before = json.dumps(extra, sort_keys=True)
            if pipeline:
                extra["pipeline"] = pipeline
            else:
                extra.pop("pipeline", None)
            after = json.dumps(extra, sort_keys=True)
            if after != before:
                con.execute(
                    "update agents set extra_json=? where slug=?", (after, slug)
                )
                changed += 1
            if (current_provider or "") != provider:
                con.execute(
                    "update agents set provider=? where slug=?", (provider, slug)
                )
                changed += 1
        con.commit()
    finally:
        con.close()

    print(
        f"agents.db synced ({db_path}): provider={provider!r} "
        f"pipeline={pipeline!r} updates={changed}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
