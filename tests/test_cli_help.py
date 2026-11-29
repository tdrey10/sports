"""Every CLI help string must render (a bare % in one crashed `hambino --help`, Nov 29)."""
import argparse

import pytest

from sportsedge.cli import build_parser


def test_top_level_help_renders(capsys):
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["--help"])
    assert exc.value.code == 0
    assert "pdo-study" in capsys.readouterr().out


def test_every_subcommand_help_renders():
    parser = build_parser()
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    assert subs
    for name, sp in subs[0].choices.items():
        assert sp.format_help(), name
