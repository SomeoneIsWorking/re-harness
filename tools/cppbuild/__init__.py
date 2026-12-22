"""Shared C++ library store and project builds; the command is tools/cpp_build.py."""


class Refused(Exception):
    """The build cannot be done as described; the message says why."""
