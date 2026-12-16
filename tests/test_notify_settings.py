"""The notification settings: who is told, of what, and how — as the deployment registers the
targets and the environment holds their credentials. Nothing a target is reached with is ever
shown; a target that cannot serve says so instead."""
import pytest

from kwiki.config import Config
from kwiki.notify import EVENTS, Target, config_version_of, serving, targets


class Standing:
    """A configuration, as the notification settings read one."""
    def __init__(self, notifications=None):
        self.notifications = notifications or {}


def test_nothing_is_told_when_notifications_are_off():
    assert targets(Standing({"targets": [{"id": "kb-owner", "type": "feishu"}]})) == []
    assert targets(Standing()) == []


def test_a_target_is_read_with_its_credentials_and_never_shows_them():
    env = {"KW_OWNER_OPEN_ID": "ou_alice", "OPS_URL": "https://ops.example.com/hook",
           "OPS_SECRET": "signing-secret"}
    stood = targets(Standing({
        "enabled": True,
        "targets": [
            {"id": "kb-owner", "type": "feishu", "recipient_env": "KW_OWNER_OPEN_ID",
             "events": ["conflict.added", "decision.stale", "build.failed"], "detail": "detailed"},
            {"id": "ops", "type": "webhook", "url_env": "OPS_URL", "secret_env": "OPS_SECRET",
             "events": ["build.failed"]},
        ]}), env)
    owner, ops = stood
    assert (owner.id, owner.type, owner.detail, owner.enabled) == ("kb-owner", "feishu", "detailed", True)
    assert owner.recipient == "ou_alice" and not owner.problem
    assert owner.events == EVENTS
    assert (ops.url, ops.secret) == ("https://ops.example.com/hook", "signing-secret")
    # what the page may see carries none of it
    assert "ou_alice" not in str(owner.as_shown()) and "signing-secret" not in str(ops.as_shown())
    assert ops.as_shown() == {"id": "ops", "type": "webhook", "events": ["build.failed"],
                              "detail": "summary", "enabled": True, "problem": ""}
    assert serving(stood) == stood


def test_a_target_that_cannot_serve_says_why_and_the_rest_go_on():
    env = {}  # nothing held
    stood = targets(Standing({
        "enabled": True,
        "targets": [
            {"id": "kb-owner", "type": "feishu", "recipient_env": "NOT_SET", "events": []},
            {"id": "ops", "type": "carrier-pigeon"},
            {"id": "dupe", "type": "webhook", "url_env": "A", "secret_env": "B", "events": []},
            {"id": "dupe", "type": "webhook", "url_env": "A", "secret_env": "B", "events": []},
            {"id": "odd", "type": "webhook", "url_env": "A", "secret_env": "B",
             "events": ["build.failed", "meteor.fell"]},
        ]}), {"A": "https://a.example.com", "B": "s"})
    problems = {target.id: target.problem for target in stood}
    assert "环境变量 NOT_SET 未设置" in problems["kb-owner"]
    assert "未知的目标类型" in problems["ops"]
    # one id twice is ambiguous for both: neither of them may serve
    dupes = [target for target in stood if target.id == "dupe"]
    assert len(dupes) == 2 and all("重复" in target.problem for target in dupes)
    assert "未知的事件类型：meteor.fell" in problems["odd"]
    assert serving(stood) == []  # nothing here can serve


def test_a_disabled_target_keeps_its_shape_but_does_not_serve():
    stood = targets(Standing({
        "enabled": True,
        "targets": [{"id": "ops", "type": "webhook", "url_env": "U", "secret_env": "S",
                     "events": ["build.failed"], "enabled": False}]}), {"U": "https://u.example.com", "S": "k"})
    assert stood[0].enabled is False and not stood[0].problem
    assert serving(stood) == []


def test_the_configuration_of_targets_has_a_version_that_moves_with_it():
    one = config_version_of(Standing({"enabled": True, "targets": [{"id": "a", "type": "webhook"}]}))
    same = config_version_of(Standing({"enabled": True, "targets": [{"id": "a", "type": "webhook"}]}))
    moved = config_version_of(Standing({"enabled": False}))
    assert one == same and one != moved
