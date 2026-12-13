"""Memory watcher recovery and fail-closed cross-run Telegram journal.

Only redacted signatures, operation counts, message IDs and receipts are committed.
No credentials, chat ID, pending article contents or message bodies are written.
"""
import datetime as dt
import hashlib
import json
import pathlib
import re
import subprocess
import tempfile
import time

STATE = "data/memory_spot_cycle_watch_state.json"
JOURNAL = "data/memory_delivery_journal.json"
OUT = pathlib.Path("out")
UTC = dt.timezone.utc


def parse_time(value):
    try:
        value = dt.datetime.fromisoformat(value)
        return value.astimezone(UTC) if value.tzinfo else None
    except (TypeError, ValueError):
        return None


def backup_due(state, now):
    """Coverage, not merely a green run, is required to skip a backup scan."""
    now = now.astimezone(UTC)
    hour = now.replace(minute=0, second=0, microsecond=0)
    slot = hour + dt.timedelta(minutes=47 if now.minute >= 47 else 17)
    if slot > now:
        slot -= dt.timedelta(minutes=30)
    coverage = state.get("last_scan_coverage") or {}
    start = parse_time(coverage.get("started_at_kst"))
    finish = parse_time(coverage.get("finished_at_kst"))
    if not (coverage.get("complete") is True and start and finish and slot <= start <= finish <= now):
        return True
    parent = state.get("jpm_memory_cycle_20261212") or {}
    details = state.get("memory_dec13_revision_order_detail") or {}
    return bool(parent.get("event_id") == "jpm-global-memory-20261212-v1"
                and not details.get("jpm_revision_id"))


def semantic_signature(text):
    text = re.sub(r"조회\s+\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\s+KST", "조회 <TIME> KST", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def pending_digests(out=OUT):
    result = {}
    for path in sorted(pathlib.Path(out).glob("*_pending_state.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("updated_at_kst", "last_scan_count", "last_new_count"):
            data.pop(key, None)
        canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        result[path.name] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return result


def acked(active, state):
    receipt = state.get("delivery_receipt") or {}
    actual = active.get("receipt") or {}
    return (active.get("status") == "confirmed"
            and receipt.get("status") == "confirmed"
            and receipt.get("recipient_verified") is True
            and receipt.get("alert_signature") == active.get("signature")
            and receipt.get("message_ids") == actual.get("message_ids")
            and bool(actual.get("message_ids")))


def decision(doc, state, signature, digests):
    """Return new/recover/clear. Never retry an uncertain or partial delivery."""
    active = doc.get("active")
    if active:
        if acked(active, state):
            if signature == active.get("signature"):
                raise RuntimeError("memory alert already acknowledged; suppress duplicate")
        elif (active.get("status") == "confirmed" and signature
              and signature == active.get("signature") and digests == active.get("pending_digests")):
            return "recover"
        else:
            raise RuntimeError("memory delivery journal unresolved; no automatic send or state promotion")
    if not signature:
        return "clear"
    if signature in (doc.get("confirmed_signatures") or {}):
        raise RuntimeError("historically confirmed memory signature; suppress duplicate")
    return "new"


def git(*args, cwd=None):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True, stderr=subprocess.DEVNULL).strip()


def read_json(ref, path):
    if not git("ls-tree", ref, "--", path):
        return {}
    data = json.loads(git("show", f"{ref}:{path}"))
    if not isinstance(data, dict):
        raise ValueError("invalid memory journal or state")
    return data


class RemoteJournal:
    def __init__(self):
        self.doc = None

    def refresh(self):
        git("fetch", "--quiet", "origin", "main")
        self.ref = git("rev-parse", "origin/main")
        self.doc = read_json(self.ref, JOURNAL)
        self.state = read_json(self.ref, STATE)

    def persist(self, replacement):
        expected = self.doc
        for attempt in range(4):
            git("fetch", "--quiet", "origin", "main")
            ref = git("rev-parse", "origin/main")
            current = read_json(ref, JOURNAL)
            if current == replacement:
                self.doc = replacement
                return
            if current != expected:
                raise RuntimeError("memory journal changed concurrently; no send")
            with tempfile.TemporaryDirectory(prefix="memory-journal-") as directory:
                work = pathlib.Path(directory) / "checkout"
                git("worktree", "add", "--quiet", "--detach", str(work), ref)
                try:
                    dest = work / JOURNAL
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(json.dumps(replacement, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
                    git("add", JOURNAL, cwd=work)
                    git("-c", "user.name=github-actions[bot]", "-c",
                        "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                        "commit", "-m", "Checkpoint memory Telegram delivery journal", cwd=work)
                    try:
                        git("push", "origin", "HEAD:refs/heads/main", cwd=work)
                        self.doc = replacement
                        return
                    except subprocess.CalledProcessError:
                        # A lost push response is resolved by rereading the exact record.
                        pass
                finally:
                    git("worktree", "remove", "--force", str(work))
            time.sleep(attempt+1)
        git("fetch", "--quiet", "origin", "main")
        if read_json("origin/main", JOURNAL) == replacement:
            self.doc = replacement
            return
        raise RuntimeError("durable memory journal checkpoint failed; no automatic resend")

    def check(self, signature, digests):
        self.refresh()
        return decision(self.doc, self.state, signature, digests)

    def begin(self, signature, digests, counts, run_id):
        if not re.fullmatch(r"[0-9a-f]{64}", signature) or not counts:
            raise ValueError("invalid memory delivery identity")
        action = self.check(signature, digests)
        if action == "recover":
            return self.doc["active"]["receipt"]
        if action != "new":
            raise RuntimeError("unexpected memory journal action")
        replacement = dict(self.doc)
        replacement["active"] = {
            "signature": signature, "pending_digests": digests,
            "status": "started", "run_id": str(run_id),
            "counts": counts, "operations": [],
        }
        self.persist(replacement)
        return None

    def progress(self, attempts):
        active = dict(self.doc["active"])
        active["operations"] = json.loads(json.dumps(attempts))
        replacement = dict(self.doc, active=active)
        self.persist(replacement)

    def finish(self, receipt):
        active = dict(self.doc["active"])
        operations = active["operations"]
        if (receipt.get("alert_signature") != active["signature"]
                or receipt.get("status") != "confirmed"
                or receipt.get("recipient_verified") is not True
                or len(operations) != len(active["counts"])
                or any(op.get("status") != "confirmed" or len(op.get("message_ids", [])) != count
                       for op, count in zip(operations, active["counts"]))
                or receipt.get("message_ids") != [i for op in operations for i in op["message_ids"]]
                or len(set(receipt["message_ids"])) != len(receipt["message_ids"])):
            raise RuntimeError("incomplete Telegram receipt; no state promotion")
        active.update(status="confirmed", receipt=receipt)
        history = dict(self.doc.get("confirmed_signatures") or {})
        history[active["signature"]] = receipt["message_ids"]
        self.persist(dict(self.doc, active=active, confirmed_signatures=history))
