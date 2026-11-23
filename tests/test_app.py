# Checks the Ctrl-C handling of the application start-up.

import signal

import pytest

from hike.app import SIGNAL_POLL_MS, install_sigint_handler


##
#  \brief Stand-in for the main window, with a scripted close() result.
#
class FakeWindow:
    ##
    #  \brief Create the stand-in.
    #
    # @param closes         value returned by close(): False when the user
    #                       cancels the close
    #
    def __init__(self, closes):
        self.closes = closes
        self.close_calls = 0
        self.handler_during_close = None

    ##
    #  \brief Record the call and the SIGINT handler active during the close.
    #
    # @return               the scripted result
    #
    def close(self):
        self.close_calls += 1
        self.handler_during_close = signal.getsignal(signal.SIGINT)
        return self.closes


##
#  \brief First Ctrl-C closes the window; a second one would kill Hike.
#
#       Covers both outcomes of the close: done, or cancelled by the user.
#       The handler is called directly instead of sending a real signal.
#
# @param qapp           pytest-qt application fixture
# @param closes         result of the window's close()
#
@pytest.mark.parametrize("closes", [True, False])
def test_sigint_closes_window(qapp, closes):
    original = signal.getsignal(signal.SIGINT)
    window = FakeWindow(closes)
    timer, handler = install_sigint_handler(qapp, window)
    try:
        assert signal.getsignal(signal.SIGINT) is handler
        assert timer.isActive()
        assert timer.interval() == SIGNAL_POLL_MS

        handler(signal.SIGINT, None)

        assert window.close_calls == 1
        assert window.handler_during_close is signal.SIG_DFL
        expected = signal.SIG_DFL if closes else handler
        assert signal.getsignal(signal.SIGINT) is expected
    finally:
        timer.stop()
        timer.deleteLater()
        signal.signal(signal.SIGINT, original)
