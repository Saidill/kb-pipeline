from typer.testing import CliRunner

from kb import PIPELINE_VERSION
from kb.cli import app

runner = CliRunner()


def test_help_works() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "KB Pipeline" in result.output


def test_version_prints_pipeline_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output.strip() == PIPELINE_VERSION
