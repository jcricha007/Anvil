"""Shared identification label for checked archive dialogs."""
from PySide6 import QtCore, QtWidgets


def archive_identity_label(directory, digest):
    label = QtWidgets.QLabel()
    label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    identity = f"Archive: {directory}\nRequest SHA-256: {digest}"
    label.setText(identity)
    label.setAccessibleName("Archive identity")
    label.setAccessibleDescription(identity)
    label.setWordWrap(True)
    label.setTextInteractionFlags(
        QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        | QtCore.Qt.TextInteractionFlag.TextSelectableByKeyboard
    )
    return label
