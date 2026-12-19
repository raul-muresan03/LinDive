"""Platform clients. The brain talks to these, never to the OS directly."""

from lindive.platform.fake import FakePlatform
from lindive.platform.subprocess_client import SubprocessPlatformClient
from lindive.platform.x11 import X11Platform

__all__ = ["FakePlatform", "SubprocessPlatformClient", "X11Platform"]
