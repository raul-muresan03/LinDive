"""Platform clients. The brain talks to these, never to the OS directly."""

from linedive.platform.fake import FakePlatform
from linedive.platform.subprocess_client import SubprocessPlatformClient
from linedive.platform.x11 import X11Platform

__all__ = ["FakePlatform", "SubprocessPlatformClient", "X11Platform"]
