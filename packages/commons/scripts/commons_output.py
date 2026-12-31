"""Atomic UTF-8 output for repository maintenance commands."""
import os
import tempfile


def replace_text(path: str, text: str) -> None:
    """Keep the previous file until the complete replacement has closed."""
    stage = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=os.path.dirname(os.path.abspath(path)),
        prefix="." + os.path.basename(path) + ".", delete=False)
    try:
        with stage:
            stage.write(text)
        os.replace(stage.name, path)
    except BaseException:
        try:
            os.unlink(stage.name)
        except FileNotFoundError:
            pass
        raise
