"""Importable fixture adapters for spawn-based process-isolation tests."""
import time


class EchoAdapter:
    def run(self, payload):
        return {"success": True, "output": {"echo": payload}}


class SlowAdapter:
    def run(self, payload):
        time.sleep(float(payload.get("seconds", 10)))
        return {"success": True, "output": {"finished": True}}
