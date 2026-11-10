"""CIDE as a Google Antigravity plugin: the files ~/.gemini/config/plugins/cide gets."""
from cidelib import config


def desired(ctx) -> dict:
    """Plugin path -> Want, in write order. Skills only for now: the plugin's own files land with j56 T2."""
    return config.skills_wanted(ctx)
