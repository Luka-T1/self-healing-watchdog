import json

from self_healing_watchdog.config import MqttConfig
from self_healing_watchdog.notify_mqtt import MqttNotifier


class FakeClient:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def publish(self, topic, payload, qos=0):
        if self.fail:
            raise OSError("broker gone")
        self.sent.append((topic, payload, qos))


def test_publishes_json_on_service_topic():
    client = FakeClient()
    n = MqttNotifier(MqttConfig(host="h", topic="plant/wd"), client=client)
    n.notify({"service": "pump", "kind": "recovered", "message": "ok"})
    topic, payload, _ = client.sent[0]
    assert topic == "plant/wd/pump"
    assert json.loads(payload)["kind"] == "recovered"


def test_publish_errors_are_swallowed():
    n = MqttNotifier(MqttConfig(host="h"), client=FakeClient(fail=True))
    n.notify({"service": "pump", "kind": "check_failed", "message": "x"})  # must not raise
