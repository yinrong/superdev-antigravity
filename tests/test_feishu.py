import json
import urllib.request

import pytest

from superdev_agy.feishu import (
    FeishuConfig,
    FeishuConfigError,
    FeishuMessageError,
    MockFeishuTransport,
    OpenApiFeishuTransport,
    _parse_message_body,
    classify_reply,
    format_beta_message,
    load_feishu_config,
    validate_beta_message,
)


def test_beta_message_redlines_and_formatting():
    assert validate_beta_message("line 1\nline 2") == "line 1\nline 2"
    with pytest.raises(FeishuMessageError):
        validate_beta_message("")
    with pytest.raises(FeishuMessageError):
        validate_beta_message("1\n2\n3\n4\n5\n6")
    with pytest.raises(FeishuMessageError):
        validate_beta_message("x" * 151)
    with pytest.raises(FeishuMessageError):
        validate_beta_message("Traceback (most recent call last):\nboom")

    long_msg = format_beta_message(
        "v0.2.0-beta.1",
        "实现了飞书内测闭环与非常非常非常非常长的一段改动说明内容用于验证自动截断绝对不超过一百五十个字符且保持五行以内",
        preview_url="http://127.0.0.1:8780",
    )
    assert len(long_msg) <= 150
    assert len(long_msg.splitlines()) <= 5

    digest_msg = format_beta_message(
        "v0.3.0-beta.1",
        "完成三段式简报与第一性原理自动检查升级并支持超长摘要自动截断保证消息合规",
        preview_url="http://127.0.0.1:8780",
        brief_digest="原理1/改动2/AI自查修1",
    )
    assert "摘要：原理1/改动2/AI自查修1" in digest_msg
    assert len(digest_msg) <= 150
    assert len(digest_msg.splitlines()) <= 5


def test_conservative_reply_classifier():
    assert classify_reply("通过") == "approved"
    assert classify_reply("LGTM!") == "approved"
    assert classify_reply("ok，没问题") == "approved"
    assert classify_reply("没问题。") == "approved"
    assert classify_reply("ok，但是还有点小问题") == "feedback"

    # Conditional or objection phrases MUST be treated as feedback
    assert classify_reply("不通过，按钮点不动") == "feedback"
    assert classify_reply("ok但是入口还要找半天") == "feedback"
    assert classify_reply("可以不过有个问题") == "feedback"
    assert classify_reply("lgtm?") == "feedback"
    assert classify_reply("首屏加载太慢") == "feedback"


def test_parse_post_and_image_and_download_resource(monkeypatch, tmp_path):
    post_json = json.dumps({
        "title": "实机反馈",
        "content": [
            [{"tag": "text", "text": "按钮太小"}, {"tag": "img", "image_key": "img_v3_demo_001"}],
        ],
    }, ensure_ascii=False)
    txt, key = _parse_message_body(post_json, "post")
    assert "实机反馈" in txt and "按钮太小" in txt
    assert key == "img_v3_demo_001"

    img_txt, img_key = _parse_message_body(json.dumps({"image_key": "img_v3_shot"}), "image")
    assert img_key == "img_v3_shot" and "img_v3_shot" in img_txt

    cfg = FeishuConfig(app_id="cli_test", app_secret="sec_test", default_p2p_chat_id="oc_demo")
    tr = OpenApiFeishuTransport(cfg)
    monkeypatch.setattr(tr, "_tenant_token", lambda: "t-token-demo")

    class _FakeResp:
        def __init__(self, raw: bytes):
            self._raw = raw
        def read(self):
            return self._raw
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=30.0: _FakeResp(b"\x89PNG\r\nfake"))
    out = tr.download_resource("om_123", "img_v3_shot", tmp_path / "shot.png")
    assert out.is_file() and out.read_bytes().startswith(b"\x89PNG")


def test_load_feishu_config_and_openapi_transport(tmp_path, monkeypatch):
    cfg_path = tmp_path / "feishu.json"
    cfg_path.write_text(
        json.dumps({
            "app_id": "cli_test",
            "app_secret": "sec_test",
            "default_receive_id": "ou_owner",
            "bot_open_id": "ou_bot",
        }),
        encoding="utf-8",
    )
    cfg = load_feishu_config(cfg_path)
    assert cfg.app_id == "cli_test"
    assert cfg.default_receive_id_type == "open_id"

    monkeypatch.setenv("FEISHU_DEFAULT_P2P_CHAT_ID", "oc_env_chat")
    cfg2 = load_feishu_config(cfg_path)
    assert cfg2.default_p2p_chat_id == "oc_env_chat"

    bad_path = tmp_path / "missing.json"
    monkeypatch.delenv("FEISHU_APP_ID", raising=False)
    monkeypatch.delenv("FEISHU_APP_SECRET", raising=False)
    with pytest.raises(FeishuConfigError):
        load_feishu_config(bad_path)

    # Monkeypatch urllib.request.urlopen to test OpenApiFeishuTransport end-to-end
    class _FakeResp:
        def __init__(self, obj):
            self._b = json.dumps(obj).encode("utf-8")

        def read(self):
            return self._b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=15):
        u = req.full_url
        if u.endswith("/tenant_access_token/internal"):
            return _FakeResp({"code": 0, "tenant_access_token": "t-tok"})
        if u.endswith("/bot/v3/info"):
            return _FakeResp({"code": 0, "bot": {"app_name": "test-bot", "open_id": "ou_bot", "activate_status": 2}})
        if "/im/v1/messages?" in u and req.get_method() == "POST":
            return _FakeResp({"code": 0, "data": {"message_id": "om_1", "chat_id": "oc_1", "create_time": "2000"}})
        if "/im/v1/messages?" in u and req.get_method() == "GET":
            return _FakeResp({
                "code": 0,
                "data": {
                    "items": [
                        {"message_id": "om_bot", "create_time": "2100", "msg_type": "text", "sender": {"id": "ou_bot", "sender_type": "app"}, "body": {"content": '{"text":"hi"}'}},
                        {"message_id": "om_old", "create_time": "1500", "msg_type": "text", "sender": {"id": "ou_owner", "sender_type": "user"}, "body": {"content": '{"text":"old"}'}},
                        {"message_id": "om_new", "create_time": "2500", "msg_type": "text", "sender": {"id": "ou_owner", "sender_type": "user"}, "body": {"content": '{"text":"通过"}'}},
                    ]
                },
            })
        raise AssertionError(f"Unexpected URL: {u}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    transport = OpenApiFeishuTransport(cfg)
    diag = transport.diagnose()
    assert diag["ok"] is True and diag["app_name"] == "test-bot"
    sent = transport.send_text("【内测 v0.1】请验收\n回复：通过")
    assert sent.message_id == "om_1" and sent.chat_id == "oc_1"
    replies = transport.fetch_replies("oc_1", since_ms=2000)
    assert len(replies) == 1 and replies[0].text == "通过"


def test_mock_feishu_transport():
    m = MockFeishuTransport()
    s = m.send_text("【内测 v1】ok\n回复：通过")
    assert s.message_id.startswith("om_mock_out_")
    m.queue_reply("字体太小")
    got = m.fetch_replies(s.chat_id, since_ms=s.create_time_ms)
    assert len(got) == 1 and got[0].text == "字体太小"
