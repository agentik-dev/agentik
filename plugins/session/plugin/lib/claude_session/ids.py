"""Identifiers shared by hook payloads and persisted session state."""
import re

SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}\Z")
