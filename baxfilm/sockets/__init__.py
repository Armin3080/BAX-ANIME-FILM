"""Socket.IO event handlers. Importing the submodules registers their handlers."""


def register_socket_handlers() -> None:
    from sockets import chat, rooms, video, voice  # noqa: F401  (import side effects register events)
