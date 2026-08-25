from types import SimpleNamespace

import cli as cli_module
from cli import HermesCLI


def test_response_label_names_the_exact_active_agent_model():
    cli = HermesCLI.__new__(HermesCLI)
    cli.model = "configured-model"
    cli.agent = SimpleNamespace(model="gpt-5.6-sol-900k")

    assert cli._response_label(" ⚕ Hermes ") == " ⚕ Hermes · gpt-5.6-sol-900k "


def test_streamed_response_header_names_the_exact_active_model(monkeypatch):
    cli = HermesCLI.__new__(HermesCLI)
    cli.model = "configured-model"
    cli.agent = SimpleNamespace(model="gpt-5.6-sol-900k")
    cli.show_reasoning = False
    cli.show_timestamps = False
    cli.final_response_markdown = "raw"
    cli._reasoning_box_opened = False
    cli._stream_box_opened = False
    cli._stream_buf = ""
    cli._stream_table_buf = []
    cli._in_stream_table = False
    cli._close_reasoning_box = lambda: None
    cli._scrollback_box_width = lambda width=None: 80

    skin = SimpleNamespace(
        get_branding=lambda *_args: " ⚕ Hermes ",
        get_color=lambda *_args: "#FFF8DC",
    )
    monkeypatch.setattr("hermes_cli.skin_engine.get_active_skin", lambda: skin)
    rendered = []
    monkeypatch.setattr(cli_module, "_cprint", rendered.append)

    cli._emit_stream_text("Hello\n")

    assert any("⚕ Hermes · gpt-5.6-sol-900k" in line for line in rendered)
