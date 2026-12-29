"""Persistence for the budget policy."""

from __future__ import annotations

import json
import os
from dataclasses import asdict

from . import config, store
from .budget import Policy

POLICY_FILE = "policy.json"


def load_policy(env=None) -> Policy:
    try:
        p = config.state_dir(os.environ if env is None else env) / POLICY_FILE
        d = json.loads(store.read_regular(p))
        if not isinstance(d, dict):
            return Policy()
        pol = Policy(
            reserve_pct=float(d.get("reserve_pct", 8.0)),
            notice_pct=float(d.get("notice_pct", 80.0)),
            winddown_pct=float(d.get("winddown_pct", 90.0)),
        )
        pol.validate()
        return pol
    except (OSError, ValueError, TypeError, OverflowError):
        return Policy()


def save_policy(policy: Policy, env=None) -> None:
    policy.validate()
    root = config.ensure_dirs(env)
    store._write_private(root / POLICY_FILE, json.dumps(asdict(policy), indent=2))
