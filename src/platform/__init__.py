"""Platform clients. The brain talks to these, never to the OS directly."""

from src.platform.fake import FakePlatform
from src.platform.subprocess_client import SubprocessPlatformClient
from src.platform.x11 import X11Platform

__all__ = ["FakePlatform", "SubprocessPlatformClient", "X11Platform"]
