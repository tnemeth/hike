# Reporting of background jobs to the GUI thread.

from hike.qt import QtCore, Signal


##
#  \brief Carrier of job results, from the worker threads to the GUI thread.
#
#       Each service (tile loader, router, place search) creates one, without
#       parent, and its jobs keep a reference to it. When the service is
#       deleted while a job still runs (window closed during a download), the
#       job still emits on a living object; Qt has dropped the connection to
#       the deleted service, so the result is simply lost.
#
class JobReporter(QtCore.QObject):
    ## Emitted with (key, result, error) when a job ends.
    done = Signal(object, object, str)
